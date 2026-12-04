# Frameline BM-to-Sage V4

Local Streamlit application. No automatic posting or Sage API connection. The target is the supplied Intacct-style Order Entry schema; Sage 50 support is NOT verified.

## Install (Windows PowerShell)
Open this extracted folder in VS Code, then run:

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    New-Item -ItemType Directory -Force private
    Copy-Item sage_config.example.json private\sage_config.json
    .\.venv\Scripts\python.exe -m unittest -v
    .\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501

## Administrator setup
Edit private/sage_config.json locally. Do not commit it. Transfer only independently verified customer mappings and existing job numbers from V3. Set target_company to the exact approved test company. Verify S1, unit, type, state and tax settings against Sage. Supply existing_jobs_as_of and held_jobs_as_of as actual timezone-aware ISO timestamps from fresh reviewed registers (e.g. YYYY-MM-DDTHH:MM:SS+00:00). Never update timestamps without refreshing the records. held_jobs maps job identifiers to reasons; use an empty dictionary only if the reviewed register contains no held jobs. Confirm hold_register_confirmed only after verification. Job matching is case-insensitive and preserves leading zeros. The approved job_pattern defaults to alphanumeric identifiers. The job_field must be an approved column in the template. If CUSTOMERPONUMBER is chosen, allow_po_overwrite must be explicitly approved; the original PO remains in reconciliation but not in Sage. If a separate supported job field exists, use it instead. Tax defaults must be confirmed or a supported tax field/code supplied. VAT rate is a single approved rate per batch, not mixed-rate support. Default policies hold missing delivery dates and zero values; order_date fallback and zero-value acceptance require explicit finance approval. Set approved true only after all checks. Do not use test customer IDs in production.

## Finance workflow
1. Upload source and approved template (CSV/XLS/XLSX).
2. Review counts, exceptions and reconciliation. Unparseable monetary values block export. Rejected and held rows are excluded; rejected takes precedence when both apply.
3. Review actual Sage settings, current register and target company. Enter reviewer label and approve.
4. Download the ZIP. Archive it securely. Extract and upload only Sage_Import.csv in a controlled Sage test company. The other files are audit records, not import files.
5. Verify the actual posted job numbers, net, tax and gross in Sage. Refresh the existing jobs register after every import. Never re-upload an already generated CSV without independently checking Sage.

## Reservation history
Approval atomically reserves accepted job identifiers in private/reservations.sqlite3 by target company. Keep this database on one controlled shared application installation; different copies cannot coordinate. Reservations are not proof of posting. The app intentionally has no reset button. If a batch is lost, cancelled or only partially imported, an administrator must reconcile against Sage and preserve audit evidence before any controlled reservation correction. The approved ZIP is kept in the browser session until inputs change or the session closes; archive it immediately. Local reviewer label is not authentication. Use OS access controls and backups. Local reservations cannot prevent repeated manual upload of an already downloaded file or imports outside this application.

## Tests and limitations
Eight unit tests passed in the development environment. Actual Evonet CSV was processed using simulated customer IDs and an empty test hold register, yielding 34 rows, 9 accepted, 25 held, net GBP 4345.76, VAT GBP 869.15, gross GBP 5214.91 and zero reconciliation variance. The supplied legacy XLS was not parsed in this environment because xlrd was unavailable and installation was blocked by network access. Install the requirements locally, then test the real workbook. Streamlit UI was not run in this environment. No Sage posting was attempted. Tax/gross values are expected, not actual posted values. Extra mandatory target columns, transaction grouping, mapping and import compatibility require Sage test-company verification. No live data or approved configuration is included. Reports contain sensitive operational data; open CSVs as text/import data rather than enabling spreadsheet formula execution. Keep the repository private and address previously committed live records under company policy.
