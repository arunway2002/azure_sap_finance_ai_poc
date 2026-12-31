"""Commands that run without the API. In Azure each one is a Container Apps job.

python -m invoice_app.jobs setup            tables, database user, analyzer, policy documents (run after each deployment)
python -m invoice_app.jobs read-documents   reads all PDFs that wait in the queue
python -m invoice_app.jobs index-policies   indexes new or changed policy PDFs from Blob Storage
"""
import json
import logging
import os
import sys
from pathlib import Path

import requests
from psycopg import sql

from pg import connect

from . import ai, config, invoices, policies, reading, storage

ROOT = Path(os.environ.get("PROJECT_FILES", Path(__file__).resolve().parents[2]))


def setup():
    app_role = os.environ.get("APP_DB_ROLE")            # name of the managed identity the app uses; empty on your computer
    if app_role:
        with connect(dbname="postgres", autocommit=True) as db:
            if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (app_role,)).fetchone():
                db.execute("SELECT * FROM pgaadauth_create_principal(%s, false, false)", (app_role,))
                print(f"Database user {app_role} created")
    with connect() as db:
        for script in sorted((ROOT / "database").glob("*.sql")):
            db.execute(script.read_text())
            print(f"Script {script.name} done")
        if app_role:
            role = sql.Identifier(app_role)
            for schema in map(sql.Identifier, ("sap", "ap", "rag", "agent")):
                db.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema, role))
                db.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(schema, role))
                # Other administrators, for example you with psql, can look at the tables.
                db.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO azure_pg_admin").format(schema))
                db.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO azure_pg_admin").format(schema))
            db.execute("GRANT INSERT, UPDATE, DELETE ON ap.app_user TO azure_pg_admin")
            # The audit trail can only grow. Limits, users and settings are changed by an administrator.
            db.execute(sql.SQL("REVOKE UPDATE, DELETE ON ap.review_action, ap.sap_posting FROM {}").format(role))
            db.execute(sql.SQL("REVOKE INSERT, UPDATE, DELETE ON ap.approval_limit, ap.app_user, ap.control_setting FROM {}").format(role))
        if app_role and config.AGENT_PROJECT_ENDPOINT:
            allow_supervisor(db)
        if director := os.environ.get("FINANCE_DIRECTOR"):
            db.execute("INSERT INTO ap.app_user VALUES (%s, 'Finance director') ON CONFLICT (user_name) DO NOTHING", (director,))
    if config.FOUNDRY_ENDPOINT:
        reading.create_analyzer()
        print(f"Analyzer {config.ANALYZER_ID} is ready")
    for file in sorted((ROOT / "test_data/policies").glob("*.pdf")):
        storage.save(f"policies/{file.name}", file.read_bytes())
    index()


def allow_supervisor(db):
    """Gives the hosted agent its own database user, which sees only the schema agent. Does nothing before the agent exists."""
    token = ai.project_token()
    answer = requests.get(f"{config.AGENT_PROJECT_ENDPOINT}/agents/{config.SUPERVISOR}", params={"api-version": "v1"},
                          headers={"Authorization": f"Bearer {token}"}, timeout=60)
    if answer.status_code == 404:
        return print("The supervisor is not in AI Foundry yet. Run this job again after agents/deploy.py")
    answer.raise_for_status()
    person, role = answer.json()["instance_identity"]["principal_id"], sql.Identifier(config.SUPERVISOR)
    with connect(dbname="postgres", autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (config.SUPERVISOR,)).fetchone():
            admin.execute("SELECT * FROM pgaadauth_create_principal_with_oid(%s, %s, 'service', false, false)", (config.SUPERVISOR, person))
        else:                                           # the agent was deleted and created again: it has a new identity
            admin.execute(sql.SQL('SECURITY LABEL FOR "pgaadauth" ON ROLE {} IS {}').format(role, sql.Literal(f"aadauth,oid={person},type=service")))
    db.execute(sql.SQL("GRANT USAGE ON SCHEMA agent TO {}").format(role))
    db.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA agent TO {}").format(role))
    print(f"Database user {config.SUPERVISOR} is ready")


def index():
    for name, result in policies.index_all().items():
        print(f"Policy {name}: {result}")


def read_documents():
    """A message that fails three times is taken off the queue and the document is marked as FAILED."""
    count = 0
    for message in storage.queue().receive_messages(messages_per_page=1, visibility_timeout=600):
        invoices.read_document(json.loads(message.content)["document_id"], last_try=message.dequeue_count >= 3)
        storage.queue().delete_message(message)
        count += 1
    print(f"{count} documents processed")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    commands = {"setup": setup, "read-documents": read_documents, "index-policies": index}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]]()
