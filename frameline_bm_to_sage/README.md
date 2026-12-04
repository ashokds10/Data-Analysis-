# Frameline | BM-to-Sage V3

A local Streamlit app that turns a Business Micros SageExport CSV into a Sage Order Entry import file. It does not post anything to Sage.

## Files

- `app.py`: the application (from `app_v3.py`)
- `sage_config.json`: approved mappings, maintained by the administrator
- `sage_config.example.json`: blank example of the same format
- `requirements.txt`: Python packages

## Run it in VS Code

1. Install Python 3.10 or newer from python.org (tick "Add Python to PATH" on Windows).
2. Open this folder in VS Code (File > Open Folder).
3. Open the terminal (Terminal > New Terminal) and run:
   - Windows: `python -m venv .venv` then `.venv\Scripts\activate`
   - Mac/Linux: `python3 -m venv .venv` then `source .venv/bin/activate`
4. Install the packages: `pip install -r requirements.txt`
5. Start the app: `streamlit run app.py`
6. A browser tab opens at http://localhost:8501.

## Before it produces a file

The app stops with "Administrator setup required" until `sage_config.json` contains:

- `approved: true`, set by the approver after review
- at least one customer mapping (EvoNET name to Sage customer ID)
- `job_field`, the Sage field that holds the job number
- `existing_jobs_as_of`, a timestamp no more than 24 hours old, with `existing_jobs` listing the job numbers already in Sage

The current `sage_config.json` is unapproved and empty, so the app will show the setup message and generate nothing. This is intended.

## Using it

1. Upload the Business Micros SageExport CSV.
2. Upload the Sage Order Entry template (.xls, .xlsx or .csv).
3. Review the metrics and the held orders. Held orders are excluded, with a reason.
4. Tick the confirmation box only after checking the target test company and the duplicate references.
5. Download `Sage_Import.csv`, plus the exceptions and reconciliation files.

Refresh `existing_jobs` and `existing_jobs_as_of` before each import.

## Notes

- Each order becomes one line with item `S1` and quantity 1. Product detail (windows, doors, patio) is not carried into the import. Confirm with Frameline finance that this is the intended approach.
- Test against a Sage test company before any live import.
