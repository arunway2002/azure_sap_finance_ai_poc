# SAP and Azure finance POC: supplier invoice check

A supplier invoice arrives as a PDF. The app reads it, compares it with the purchase order and the
goods receipt from SAP, and says: **ready to post**, **needs review** or **blocked**. An assistant
answers questions about the company's invoice policies and shows its sources.

![Architecture](docs/architecture.png)

**Status:** plan and starter pack. The database scripts, test data and SAP connector are ready.
The backend, the UI and the Terraform code are the next phases of the
[plan](docs/SAP_Azure_Finance_POC_Plan.docx).

| Folder | Content |
|---|---|
| `docs/` | Plan (Word), architecture picture and editable draw.io file |
| `database/` | Table scripts 01 to 05: SAP copy, invoices, policy search, matching rules |
| `sap_connector/` | Reads SAP OData into PostgreSQL; SAP simulator; one Dockerfile for both |
| `test_data/` | 15 invoice PDFs, 3 policy PDFs, SAP records, expected results |
| `tools/` | Builds the test data and checks the matching rules |

All companies, bank accounts and documents in this repository are made up.

## Try it on your computer

You need Docker Desktop and Python 3.13.

1. Copy the settings file, then open `.env` and fill in `PGPASSWORD` and `SAP_API_KEY`.
   For the simulator any text works as the key.

   ```bash
   cp .env.example .env
   ```

2. Start the database and the SAP simulator, and load the SAP data once.

   ```bash
   docker compose up --build -d
   docker compose wait sap-connector
   docker compose logs sap-connector
   ```

   The second command waits for the load to finish and reports status code 0 when it worked. The log ends with a line such as `{"run_id": 1, "sap_mode": "simulator", "rows": {"purchase_order": 7, ...}}`.

3. Check the matching rules for all 15 invoices.

   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r tools/requirements.txt
   set -a; source .env; set +a
   .venv/bin/python tools/check_expected.py
   ```

   The last line is `15 of 15 as expected`. This test uses the expected field values, so it checks the
   rules, not the reading of the PDFs.

4. Stop everything. Add `-v` to delete the local database as well.

   ```bash
   docker compose down
   ```

## Test the real SAP sandbox

1. Sign in at [api.sap.com](https://api.sap.com) with a free SAP account and choose **Show API Key** on the page of
   `API_PURCHASEORDER_2`, Purchase Order (OData V4). The older V2 API is deprecated.
2. Run the connection test. It only reads, and it does not touch the database.

   ```bash
   read -rs SAP_API_KEY && export SAP_API_KEY
   docker compose run --rm --no-deps -e SAP_MODE=sandbox -e SAP_BASE_URL= -e SAP_API_KEY sap-connector python check_sap.py
   ```

   Paste the key after the first command and press Enter. The key is not shown or stored.

If one entity shows FAIL with a 404, that API has no sandbox. Use the simulator data for it.

The sandbox has SAP's own sample records. The test invoices belong to the simulator data.

## Tests

```bash
.venv/bin/pip install -r sap_connector/requirements-simulator.txt httpx
.venv/bin/python -m pytest sap_connector/tests
```
