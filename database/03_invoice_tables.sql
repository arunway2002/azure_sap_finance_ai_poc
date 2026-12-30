-- Tables the application owns.

CREATE TABLE IF NOT EXISTS ap.control_setting (
    setting_name  text PRIMARY KEY,
    setting_value numeric NOT NULL,
    description   text NOT NULL
);
INSERT INTO ap.control_setting VALUES
    ('price_tolerance_percent', 2.0,  'Unit price may be this much above the purchase order price'),
    ('total_tolerance_amount',  0.05, 'Allowed rounding difference in totals, in invoice currency'),
    ('min_confidence',          0.80, 'Fields read with a lower confidence need a person')
ON CONFLICT (setting_name) DO NOTHING;

CREATE TABLE IF NOT EXISTS ap.approval_limit (
    approver_role  text PRIMARY KEY,
    max_gross      numeric(15,2)                           -- NULL means no upper limit
);
INSERT INTO ap.approval_limit VALUES
    ('Accounts payable clerk', 1000), ('Department manager', 10000), ('Finance director', NULL)
ON CONFLICT (approver_role) DO NOTHING;

CREATE TABLE IF NOT EXISTS ap.invoice_document (
    document_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_name    text NOT NULL,
    blob_path    text NOT NULL,
    sha256       char(64) NOT NULL UNIQUE,                 -- the same file is never processed twice
    status       text NOT NULL DEFAULT 'UPLOADED'
                 CHECK (status IN ('UPLOADED', 'EXTRACTED', 'CHECKED', 'FAILED')),
    error_message text,
    uploaded_by  text,
    uploaded_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ap.invoice (
    invoice_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id     bigint NOT NULL UNIQUE REFERENCES ap.invoice_document ON DELETE CASCADE,
    invoice_number  text,
    invoice_date    date,
    supplier_name   text,
    supplier_vat_id text,
    supplier_iban   text,
    purchase_order  varchar(10),
    currency        varchar(5),
    net_amount      numeric(15,2),
    tax_amount      numeric(15,2),
    gross_amount    numeric(15,2),
    analyzer_id     text,                                  -- which Content Understanding analyzer read it
    raw_result      jsonb,                                 -- full service answer, for audit and debugging
    extracted_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ap.invoice_line (
    invoice_id          bigint NOT NULL REFERENCES ap.invoice ON DELETE CASCADE,
    line_no             int    NOT NULL,
    purchase_order_item varchar(5),
    description         text,
    quantity            numeric(15,3),
    unit_price          numeric(15,4),
    line_amount         numeric(15,2),
    PRIMARY KEY (invoice_id, line_no)
);

CREATE TABLE IF NOT EXISTS ap.field_confidence (
    invoice_id  bigint NOT NULL REFERENCES ap.invoice ON DELETE CASCADE,
    field_name  text   NOT NULL,
    confidence  numeric(5,4) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    source_page int,
    PRIMARY KEY (invoice_id, field_name)
);

-- Every human decision is a new row. Rows are never updated, so this is the audit trail.
CREATE TABLE IF NOT EXISTS ap.review_action (
    action_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id  bigint NOT NULL REFERENCES ap.invoice,
    action      text   NOT NULL CHECK (action IN ('APPROVED', 'REJECTED', 'CORRECTED', 'COMMENT')),
    comment     text,
    acted_by    text   NOT NULL,
    acted_at    timestamptz NOT NULL DEFAULT now()
);

-- What the rules said at that moment, and the corrected values. Added later, so they are nullable.
ALTER TABLE ap.review_action ADD COLUMN IF NOT EXISTS finding_codes text;
ALTER TABLE ap.review_action ADD COLUMN IF NOT EXISTS changes jsonb;

-- The SAP document that was created for an approved invoice (transaction MIRO).
CREATE TABLE IF NOT EXISTS ap.sap_posting (
    invoice_id       bigint PRIMARY KEY REFERENCES ap.invoice,
    supplier_invoice varchar(10) NOT NULL,
    fiscal_year      varchar(4)  NOT NULL,
    sap_mode         text        NOT NULL,
    request_body     jsonb       NOT NULL,
    posted_by        text        NOT NULL,
    posted_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (supplier_invoice, fiscal_year)
);

-- Who may approve how much. A user without a row here counts as a clerk.
CREATE TABLE IF NOT EXISTS ap.app_user (
    user_name     text PRIMARY KEY,
    approver_role text NOT NULL REFERENCES ap.approval_limit
);
INSERT INTO ap.app_user VALUES
    ('anna.clerk',    'Accounts payable clerk'),
    ('max.manager',   'Department manager'),
    ('dora.director', 'Finance director')
ON CONFLICT (user_name) DO NOTHING;

CREATE INDEX IF NOT EXISTS ix_invoice_po ON ap.invoice (purchase_order);
CREATE INDEX IF NOT EXISTS ix_invoice_number ON ap.invoice (supplier_vat_id, invoice_number);
