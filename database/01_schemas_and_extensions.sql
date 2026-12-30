-- Run once per database. On Azure, first allow the extension:
--   server parameter azure.extensions = VECTOR   (Terraform sets this)
CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA IF NOT EXISTS sap;   -- copy of the few SAP records the POC needs (read only for the app)
CREATE SCHEMA IF NOT EXISTS ap;    -- invoices read from PDFs, checks and decisions
CREATE SCHEMA IF NOT EXISTS rag;   -- policy documents, chunks and vectors
