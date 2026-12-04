"""
Frameline | daily BM-to-Sage import (command line).

Each day:
  1. Export the Sage "Sales Orders By Product" report (SO_PROD) - run it today.
  2. Export the EvoNET SageExport CSV for the day.
  3. Run this script.

What it does:
  - Reads the last Sage order number from the report.
  - Keeps only EvoNET jobs with a number ABOVE that last number (the new jobs).
  - Sends every other row to the exceptions file with a reason.
  - Applies the same validation and transformation as app.py (customer mapping,
    dates, VAT check, quantities, one S1 line per order).
  - Writes Sage_Import.csv, Exceptions.csv and Reconciliation.csv to a dated folder.

It refuses to write an import file unless sage_config.json is approved
and the Sage report is less than 24 hours old.

Usage (from the frameline_bm_to_sage folder):
  python daily_import.py --evonet SageExport.csv --sage-report SO_PROD.xlsx --template Order_Entry_transactions.xls
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pandas as pd

# Reuse the validated rules from the Streamlit app so both stay in step.
from app import convert, template_columns, PRODUCTS

ROOT = Path(__file__).resolve().parent


def read_sage_report(path):
    """Return (set of order numbers as strings, report timestamp as aware datetime, last number as int)."""
    raw = pd.read_excel(path, header=None, dtype=str).fillna('')

    # Report run date and time are in the first two rows.
    run_date = raw.iloc[0, 2].strip()   # e.g. '2026-11-27 00:00:00'
    run_time = raw.iloc[1, 2].strip()   # e.g. '14:29:12'
    if not run_time:
        run_time = raw.iloc[1, 2] or ''
    try:
        stamp = datetime.strptime(f"{run_date[:10]} {run_time}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        raise SystemExit('Could not read the run date and time from the Sage report (rows 1-2).')

    # Order rows: column 1 holds the order number as digits.
    orders = raw[raw[1].str.fullmatch(r'\d+', na=False)][1].str.lstrip('0')
    numbers = {int(x) for x in orders if x}
    if not numbers:
        raise SystemExit('No order numbers found in the Sage report.')
    return {str(n) for n in numbers}, stamp, max(numbers)


def read_evonet(path):
    df = pd.read_csv(path, dtype=str, encoding='utf-8-sig', keep_default_na=False)
    df.columns = df.columns.str.strip()
    return df


def load_config():
    cfg = json.loads((ROOT / 'sage_config.json').read_text())
    return cfg


def main():
    ap = argparse.ArgumentParser(description='Frameline daily BM-to-Sage import')
    ap.add_argument('--evonet', required=True, help='EvoNET SageExport CSV')
    ap.add_argument('--sage-report', required=True, help='Sage Sales Orders By Product report (xlsx)')
    ap.add_argument('--template', required=True, help='Sage Order Entry template (xls/xlsx/csv)')
    ap.add_argument('--out', default='output', help='Output folder (default: ./output)')
    args = ap.parse_args()

    # 1. Config gate - same rule as the app.
    cfg = load_config()
    if not cfg.get('approved'):
        raise SystemExit('Stopped: sage_config.json is not approved. The approver must set "approved": true.')
    if not cfg.get('customers'):
        raise SystemExit('Stopped: no customer mappings in sage_config.json.')
    if not str(cfg.get('job_field', '')).strip():
        raise SystemExit('Stopped: job_field is empty in sage_config.json.')
    if cfg.get('item_id') != 'S1':
        raise SystemExit('Stopped: item_id must be S1.')

    # 2. Sage report: existing orders, last number, freshness.
    existing, stamp, last_no = read_sage_report(args.sage_report)
    age = datetime.now(timezone.utc) - stamp
    if age < timedelta(0) or age > timedelta(hours=24):
        raise SystemExit(f'Stopped: the Sage report is from {stamp:%Y-%m-%d %H:%M} UTC. Run a new report today.')
    cfg['existing_jobs'] = sorted(existing, key=int)
    cfg['existing_jobs_as_of'] = stamp.isoformat()

    # 3. EvoNET export: split into new jobs and exceptions.
    ev = read_evonet(args.evonet)
    exceptions = []
    candidates = []
    for _, r in ev.iterrows():
        job = str(r['JobNumber']).strip()
        if not re.fullmatch(r'\d+', job):
            exceptions.append({'JobNumber': job, 'Customer': r['Customer Name'],
                               'Reason': 'Non-standard job number (suffix or typo). Needs approver decision.'})
            continue
        n = int(job)
        if n > last_no:
            candidates.append(r)
        elif str(n) in existing:
            # Already in Sage - correct to skip, not an error.
            continue
        else:
            exceptions.append({'JobNumber': job, 'Customer': r['Customer Name'],
                               'Reason': 'At or below the last Sage order number but not in Sage. Review.'})

    cand_df = pd.DataFrame(candidates, columns=ev.columns) if candidates else ev.iloc[0:0]

    # 4. Transform with the app's validated rules.
    with open(args.template, 'rb') as tf:
        cols = template_columns(tf)
    result, held, audit = convert(cand_df, cols, cfg) if len(cand_df) else (
        pd.DataFrame(columns=cols),
        pd.DataFrame(columns=['JobNumber', 'Customer', 'Reason']),
        pd.DataFrame(columns=['JobNumber', 'Customer ID', 'Original customer PO', 'Net', 'VAT', 'Gross']),
    )
    if len(held):
        exceptions.extend(held.to_dict('records'))

    # 5. Write outputs to a dated folder.
    out = Path(args.out) / datetime.now().strftime('%Y-%m-%d')
    out.mkdir(parents=True, exist_ok=True)
    result.to_csv(out / 'Sage_Import.csv', index=False, lineterminator='\r\n')
    exc = pd.DataFrame(exceptions, columns=['JobNumber', 'Customer', 'Reason'])
    exc.to_csv(out / 'Exceptions.csv', index=False)
    audit.to_csv(out / 'Reconciliation.csv', index=False)

    print(f'Sage last order number:      {last_no}')
    print(f'Sage report time (UTC):      {stamp:%Y-%m-%d %H:%M}')
    print(f'EvoNET rows read:            {len(ev)}')
    print(f'New jobs ready to import:    {len(result)}')
    print(f'Exceptions to review:        {len(exc)}')
    print(f'Output folder:               {out}')
    print('Import Sage_Import.csv only after reviewing Exceptions.csv.')


if __name__ == '__main__':
    main()