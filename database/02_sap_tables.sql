-- One table per SAP OData entity. The classic SAP table is named in each comment.
-- There are no foreign keys here on purpose: SAP is the owner of this data and
-- a limited extract may hold an item without every record it points to.

CREATE TABLE IF NOT EXISTS sap.extract_run (
    run_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sap_mode      text        NOT NULL,
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz,
    status        text        NOT NULL DEFAULT 'RUNNING' CHECK (status IN ('RUNNING', 'OK', 'FAILED')),
    rows_loaded   jsonb,
    error_message text
);

CREATE TABLE IF NOT EXISTS sap.business_partner (          -- A_BusinessPartner (BUT000)
    business_partner varchar(10) PRIMARY KEY,
    supplier         varchar(10),
    loaded_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sap.supplier (                  -- A_Supplier (LFA1)
    supplier            varchar(10) PRIMARY KEY,
    supplier_name       varchar(80),
    vat_registration    varchar(20),
    posting_is_blocked  boolean NOT NULL DEFAULT false,
    payment_is_blocked  boolean NOT NULL DEFAULT false,
    loaded_at           timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sap.supplier_bank (             -- A_BusinessPartnerBank (BUT0BK)
    business_partner    varchar(10) NOT NULL,
    bank_identification varchar(4)  NOT NULL,
    iban                varchar(34),
    bank_country        varchar(3),
    loaded_at           timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (business_partner, bank_identification)
);

CREATE TABLE IF NOT EXISTS sap.purchase_order (            -- PurchaseOrder, OData V4 (EKKO)
    purchase_order   varchar(10) PRIMARY KEY,
    company_code     varchar(4),
    supplier         varchar(10),
    document_currency varchar(5),
    purchase_order_date date,
    payment_terms    varchar(4),
    loaded_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sap.purchase_order_item (       -- PurchaseOrderItem, OData V4 (EKPO)
    purchase_order       varchar(10) NOT NULL,
    purchase_order_item  varchar(5)  NOT NULL,
    item_text            varchar(40),
    plant                varchar(4),
    order_quantity       numeric(15,3),
    quantity_unit        varchar(3),
    net_price_amount     numeric(15,2),
    net_price_quantity   numeric(15,3) NOT NULL DEFAULT 1,  -- SAP price unit (PEINH): price per 1, 100 ...
    tax_code             varchar(2),
    goods_receipt_expected boolean NOT NULL DEFAULT true,
    loaded_at            timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (purchase_order, purchase_order_item)
);

CREATE TABLE IF NOT EXISTS sap.goods_movement (            -- A_MaterialDocumentItem (MATDOC / MSEG)
    material_document      varchar(10) NOT NULL,
    material_document_year varchar(4)  NOT NULL,
    material_document_item varchar(4)  NOT NULL,
    movement_type          varchar(3),                     -- 101 receipt, 102 reversal, 122 return to supplier
    purchase_order         varchar(10),
    purchase_order_item    varchar(5),
    quantity               numeric(15,3),
    quantity_unit          varchar(3),
    loaded_at              timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (material_document, material_document_year, material_document_item)
);

CREATE TABLE IF NOT EXISTS sap.supplier_invoice (          -- A_SupplierInvoice (RBKP)
    supplier_invoice   varchar(10) NOT NULL,
    fiscal_year        varchar(4)  NOT NULL,
    company_code       varchar(4),
    invoicing_party    varchar(10),
    supplier_reference varchar(16),                        -- the number printed on the supplier's invoice (XBLNR)
    document_date      date,
    document_currency  varchar(5),
    gross_amount       numeric(15,2),
    is_reversed        boolean NOT NULL DEFAULT false,
    loaded_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (supplier_invoice, fiscal_year)
);

CREATE TABLE IF NOT EXISTS sap.supplier_invoice_item (     -- A_SuplrInvcItemPurOrdRef (RSEG)
    supplier_invoice      varchar(10) NOT NULL,
    fiscal_year           varchar(4)  NOT NULL,
    supplier_invoice_item varchar(6)  NOT NULL,
    purchase_order        varchar(10),
    purchase_order_item   varchar(5),
    quantity              numeric(15,3),
    quantity_unit         varchar(3),
    item_amount           numeric(15,2),
    loaded_at             timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (supplier_invoice, fiscal_year, supplier_invoice_item)
);

CREATE INDEX IF NOT EXISTS ix_goods_movement_po ON sap.goods_movement (purchase_order, purchase_order_item);
CREATE INDEX IF NOT EXISTS ix_supplier_invoice_ref ON sap.supplier_invoice (invoicing_party, supplier_reference);
CREATE INDEX IF NOT EXISTS ix_supplier_invoice_item_po ON sap.supplier_invoice_item (purchase_order, purchase_order_item);
