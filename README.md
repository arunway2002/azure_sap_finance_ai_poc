# SAP and Azure finance POC: supplier invoice check

A supplier invoice arrives as a PDF. The app reads it, compares it with the purchase order and the
goods receipt from SAP, and says: **ready to post**, **needs review** or **blocked**. An assistant
answers questions about the company's invoice policies and shows its sources.

![List of invoices with the result of the check](docs/images/invoice_list.png)

The rules compare every line with the order and the goods receipt, and show the reason:

<img src="docs/images/three_way_match.png" alt="Three-way match with a price above the order" width="620">

## Architecture

![Architecture](docs/architecture.png)

**Status:** complete code for a proof of concept. Everything that runs on a computer is tested end to end with
the SAP simulator. The Terraform code is validated and tested with mocked Azure answers, and dev runs
in a real subscription, with the agent team and Genie. SAP data is loaded into
Azure Databricks, and Genie answered 8 of 8 test questions correctly. uat and prod are not deployed yet.

| Folder | Content |
|---|---|
| `docs/` | [Azure setup guide](docs/Azure_Setup_Guide.docx) (all steps), the original [plan](docs/SAP_Azure_Finance_POC_Plan.docx), architecture picture and draw.io file |
| `docs/Agent_Guide.docx` | [Agent guide](docs/Agent_Guide.docx): set up, run and validate the agent team, on your computer and in AI Foundry |
| `docs/Agent_Azure_Guide.docx` | [Agent team in Azure](docs/Agent_Azure_Guide.docx): step by step, with the expected result of each step |
| `docs/Databricks_Guide.docx` | [Databricks guide](docs/Databricks_Guide.docx): bronze, silver, gold and Genie, step by step (optional) |
| `docs/requirements/` | [BRD](docs/requirements/BRD.docx) (business), [PRD](docs/requirements/PRD.docx) (product), [FRD](docs/requirements/FRD.docx) (functions, rules, traceability) |
| `docs/data_model/` | [Data_Model.drawio](docs/data_model/Data_Model.drawio) with conceptual, logical and physical model (27 tables) and [ERD](docs/data_model/ERD.png), the [Databricks tables](docs/data_model/Databricks.png), and the [process flow](docs/data_model/Process_Flow.png) |
| `docs/sap_reference/` | [SAP tables in Excel](docs/sap_reference/SAP_Tables.xlsx), [ERD of the SAP tables this POC uses](docs/sap_reference/POC_SAP_ERD.png), and a [reference ERD of 120 core SAP tables](docs/sap_reference/SAP_Reference_ERD.drawio) for future POCs |
| `infra/` | Terraform modules, environments shared, dev, uat and prod, scripts for state, images and releases |
| `backend/` | FastAPI backend, MCP server with 8 read-only tools, jobs |
| `ui/` | React UI, served by nginx |
| `sap_connector/` | Reads SAP OData into PostgreSQL; copies data to Databricks; SAP simulator |
| `sap_mcp/` | SAP MCP server: 5 read-only tools that read SAP live over OData |
| `agents/` | Agent team: supervisor (LangGraph), four sub-agents, connection to Genie, deployment script for AI Foundry |
| `databricks/` | Notebooks for Azure Databricks: setup, bronze, silver, gold, checks and Genie Agent (optional) |
| `database/` | Table scripts 01 to 06: SAP copy, invoices, policy search, matching rules, agent runs |
| `bruno/` | API and MCP requests with tests for Bruno |
| `test_data/` | 15 invoice PDFs, 3 policy PDFs, SAP records, made-up order history, expected results |
| `tools/` | Builds the test data, checks the rules, tests the running app |

All companies, bank accounts and documents in this repository are made up.

## What it shows

- **Three-way match** in SQL: invoice, purchase order and goods receipt, with price tolerance, duplicate check, bank
  account check and blocked suppliers. AI only reads the PDF. It never decides about money.
- **Control:** approval limits by role, four-eyes rule, audit trail.
- **SAP:** purchase-to-pay flow, journal entry preview as in MIRO, posting to the simulator with a CSRF token,
  payables by due date, live reads from the SAP API sandbox.
- **RAG:** policies in Blob Storage, vectors and keyword search in PostgreSQL, answers with sources.
- **Agent team (optional):** a supervisor asks an invoice, SAP, policy and review agent one after the other. Every step is logged in
  PostgreSQL and shown on the page *Agent runs*. The agents only read. They are switched off until you switch them on.
  Use them with the SAP simulator: [SAP's API policy](https://help.sap.com/doc/sap-api-policy/latest/en-US/API_Policy_latest.pdf)
  (section 2.2.2) forbids AI agents that choose API calls themselves, outside the ways that SAP approves.
- **Databricks and Genie (optional):** SAP data in the layers bronze, silver and gold. The supervisor asks a Genie Agent over MCP
  about price differences, spend and open deliveries. The rules still decide with PostgreSQL only.
- **Azure without passwords:** managed identities for database, storage and AI. Two secrets stay in Key Vault, and a third one with Genie.

## Run it on your computer

You need Docker Desktop. The text layer of the PDFs is read locally, so Azure is not needed. The scanned invoice
`INV_14` has no text layer, so it goes to review here.

1. Copy the settings file, then open `.env` and fill in `PGPASSWORD`, `SAP_API_KEY` and `MCP_API_KEY`.
   Any text works for the simulator.

   ```bash
   cp .env.example .env
   ```

2. Start everything.

   ```bash
   docker compose up --build -d --wait ui
   ```

3. Open <http://localhost:3010> and upload the PDFs from `test_data/invoices`. Change the person at the top right to
   approve: Anna uploads, Max approves up to 10,000 EUR. The API description is at <http://localhost:8010/api/docs>.

To switch on the agent team, remove the `#` from `AGENTS_ENABLED` and `COMPOSE_PROFILES` in `.env` and start again
with `docker compose up --build -d --wait ui sap-mcp supervisor`. Without a model the agents collect the facts but
write no text.

Stop with `docker compose down`. Add `-v` to delete the local database as well.

## Deploy to Azure

Follow the [Azure setup guide](docs/Azure_Setup_Guide.docx). In short: `infra/scripts/bootstrap.sh`, then Terraform in
`infra/environments/shared`, `infra/scripts/build_images.sh`, Terraform in `infra/environments/dev`, and the setup job.

Optional, all steps in the [Databricks guide](docs/Databricks_Guide.docx): `databricks = "on"` in `infra/environments/dev/terraform.tfvars` also creates an Azure Databricks workspace. It
costs money every day while it exists. `"off"` deletes it with everything in it.
With `genie_agent_id` the supervisor can also ask a Genie Agent in this workspace over MCP (`agents/genie.py`), at most once
in a run. It signs in with a service principal of Databricks (`genie_client_id`). You put its secret into Key Vault yourself,
with the name `databricks-client-secret`.

The notebooks in `databricks/` bring SAP data through the layers bronze, silver and gold. `sap_connector/lake.py` copies the data
from the simulator, the results of the rules and made-up history (`tools/build_history.py`, 1,500 orders) to Databricks, and starts
the Databricks job `invoice-lake`. Order: `00_setup` once, then the container job `job-<project>-<environment>-lake`, then `05_genie`.
Bank accounts, VAT IDs, PDFs and user names are not copied. Tests: `pytest databricks/tests` (needs Java 17).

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

## Test the MCP server

```bash
set -a; source .env; set +a
npx @modelcontextprotocol/inspector --cli http://localhost:8010/mcp --transport http --header "Authorization: Bearer $MCP_API_KEY" --method tools/list
```

Without `--cli` the Inspector opens in the browser.

## Tests

```bash
set -a; source .env; set +a
python3 tools/smoke_test.py                                     # 41 checks of the running app, needs an empty database
python3 tools/agent_test.py                                     # 13 checks of the agent team, after the smoke test
(cd bruno && npx @usebruno/cli@4 run --env local)               # 24 requests with tests

python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt -r sap_connector/requirements.txt -r sap_connector/requirements-simulator.txt pytest httpx
.venv/bin/python -m pytest backend/tests
.venv/bin/python -m pytest sap_connector/tests
.venv/bin/python -m pytest sap_mcp/tests
.venv/bin/pip install -r agents/requirements.txt && .venv/bin/python -m pytest agents/tests
.venv/bin/python tools/check_expected.py                        # the rules for all 15 invoices
```

GitHub Actions runs the same tests, except the last one, and checks the Terraform code.
