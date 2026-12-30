"""Opens a PostgreSQL connection. Host, database and user come from the PG* environment variables.

PG_AUTH=password  uses PGPASSWORD (your computer)
PG_AUTH=entra     uses a token of the managed identity (Azure), so there is no database password at all
"""
import os

import psycopg

_credential = None


def connect(**options):
    global _credential
    if os.environ.get("PG_AUTH", "password") == "entra":
        if _credential is None:
            from azure.identity import DefaultAzureCredential
            _credential = DefaultAzureCredential()        # reads AZURE_CLIENT_ID and keeps the token until it expires
        options["password"] = _credential.get_token("https://ossrdbms-aad.database.windows.net/.default").token
        options.setdefault("sslmode", "require")
    return psycopg.connect(connect_timeout=20, **options)
