"""FastAPI backend. Documentation: /api/docs. MCP endpoint: /mcp."""
import csv
import io
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, ConfigDict, Field
from sap_client import SapError

from . import agent_api, config, invoices, policies, sap
from .config import AppError
from .db import row
from .mcp_server import server
from .users import current_user, profile

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)
# The key below protects /mcp, so the host name does not need a second check.
mcp_app = server.streamable_http_app(stateless_http=True, json_response=True,
                                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))


@asynccontextmanager
async def lifespan(_):
    async with server.session_manager.run():
        yield


app = FastAPI(title="SAP and Azure invoice check", version="1.0.0", lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
api = APIRouter(prefix="/api")
User = Annotated[str, Depends(current_user)]


@app.middleware("http")
async def protect_mcp(request: Request, call_next):
    if request.url.path.startswith("/mcp"):
        sent = request.headers.get("Authorization", "").encode()
        if not config.MCP_API_KEY or not secrets.compare_digest(sent, f"Bearer {config.MCP_API_KEY}".encode()):
            return JSONResponse({"detail": "A valid MCP key is needed: Authorization: Bearer <MCP_API_KEY>"}, 401)
    return await call_next(request)


@app.exception_handler(AppError)
def app_error(_, error):
    return JSONResponse({"detail": str(error)}, error.status)


@app.exception_handler(SapError)
def sap_error(_, error):
    return JSONResponse({"detail": str(error)}, 502)


@app.exception_handler(psycopg.OperationalError)
def database_error(_, error):
    log.error("Database: %s", error)
    return JSONResponse({"detail": "The database cannot be reached. It may be stopped."}, 503)


class Action(BaseModel):
    action: Literal["APPROVED", "REJECTED", "COMMENT"]
    comment: str | None = Field(None, max_length=1000)


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invoice_number: str | None = Field(None, max_length=50)
    invoice_date: date | None = None
    supplier_name: str | None = Field(None, max_length=200)
    supplier_vat_id: str | None = Field(None, max_length=30)
    supplier_iban: str | None = Field(None, max_length=50)
    purchase_order: str | None = Field(None, max_length=20)
    currency: str | None = Field(None, max_length=5)
    net_amount: Decimal | None = Field(None, max_digits=15, decimal_places=2)
    tax_amount: Decimal | None = Field(None, max_digits=15, decimal_places=2)
    gross_amount: Decimal | None = Field(None, max_digits=15, decimal_places=2)


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purchase_order_item: str | None = Field(None, max_length=10)
    description: str | None = Field(None, max_length=500)
    quantity: Decimal | None = Field(None, max_digits=15, decimal_places=3)
    unit_price: Decimal | None = Field(None, max_digits=15, decimal_places=4)
    line_amount: Decimal | None = Field(None, max_digits=15, decimal_places=2)


class Correction(BaseModel):
    fields: Fields = Fields()
    lines: list[Line] | None = Field(None, max_length=200)
    comment: str | None = Field(None, max_length=1000)


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    invoice_id: int | None = None


@api.get("/health", tags=["system"])
def health():
    return {"status": "ok"}


@api.get("/ready", tags=["system"])
def ready():
    return {"database": "ok", "purchase_orders": row("SELECT count(*) AS n FROM sap.purchase_order")["n"]}


@api.get("/me", tags=["system"])
def me(user: User):
    return profile(user) | {"reader": "Content Understanding" if config.FOUNDRY_ENDPOINT else "local text reader"}


@api.post("/invoices", status_code=201, tags=["invoices"])
def upload_invoice(file: UploadFile, user: User):
    return invoices.upload(file.filename or "invoice.pdf", file.file.read(config.MAX_FILE_BYTES + 1), user)


@api.get("/invoices", tags=["invoices"])
def list_invoices(user: User, decision: Literal["READY_TO_POST", "NEEDS_REVIEW", "BLOCKED", "POSTED"] | None = None):
    return invoices.listing(decision)


@api.get("/invoices/{invoice_id}", tags=["invoices"])
def get_invoice(invoice_id: int, user: User):
    return invoices.detail(invoice_id)


@api.get("/invoices/{invoice_id}/pdf", tags=["invoices"])
def get_pdf(invoice_id: int, user: User):
    return Response(invoices.pdf(invoice_id), media_type="application/pdf", headers={"X-Content-Type-Options": "nosniff"})


@api.patch("/invoices/{invoice_id}", tags=["review"])
def correct_invoice(invoice_id: int, body: Correction, user: User):
    return invoices.correct(invoice_id, body.fields.model_dump(exclude_unset=True),
                            None if body.lines is None else [line.model_dump() for line in body.lines], body.comment, user)


@api.post("/invoices/{invoice_id}/actions", tags=["review"])
def review_invoice(invoice_id: int, body: Action, user: User):
    return invoices.review(invoice_id, body.action, body.comment, user)


@api.get("/invoices/{invoice_id}/posting-preview", tags=["sap"])
def posting_preview(invoice_id: int, user: User):
    return invoices.posting_preview(invoice_id)


@api.post("/invoices/{invoice_id}/post", tags=["sap"])
def post_invoice(invoice_id: int, user: User):
    return invoices.post_to_sap(invoice_id, user)


@api.post("/documents/{document_id}/retry", tags=["invoices"])
def retry_document(document_id: int, user: User):
    return invoices.retry(document_id)


@api.get("/reports/summary", tags=["reports"])
def report_summary(user: User):
    return invoices.summary()


@api.get("/reports/invoices.csv", tags=["reports"])
def report_csv(user: User):
    names = ("invoice_number", "supplier_name", "purchase_order", "gross_amount", "currency", "decision", "finding_codes",
             "last_action", "file_name")
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(names)
    for i in invoices.listing():
        # A text that starts like a formula would run in Excel, so it gets a leading apostrophe.
        writer.writerow([f"'{v}" if isinstance(v := i[n], str) and v[:1] in "=+-@\t\r" else v for n in names])
    return Response("\ufeff" + out.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=invoices.csv"})


@api.get("/sap/orders", tags=["sap"])
def sap_orders(user: User):
    return sap.orders()


@api.get("/sap/orders/{purchase_order}", tags=["sap"])
def sap_order_flow(purchase_order: str, user: User):
    return sap.order_flow(purchase_order)


@api.get("/sap/payables", tags=["sap"])
def sap_payables(user: User):
    return sap.payables()


@api.get("/sap/catalog", tags=["sap"])
def sap_catalog(user: User):
    return sap.catalog()


@api.get("/sap/live/{name}", tags=["sap"])
def sap_live(name: str, user: User, source: Literal["default", "sandbox"] = "default", top: Annotated[int, Query(ge=1, le=20)] = 5):
    return sap.live(name, source, top)


@api.get("/sap/runs", tags=["sap"])
def sap_runs(user: User):
    return sap.runs()


@api.post("/sap/refresh", tags=["sap"])
def sap_refresh(user: User):
    return sap.refresh()


@api.get("/policies", tags=["assistant"])
def policy_documents(user: User):
    return policies.documents()


@api.post("/assistant", tags=["assistant"])
def ask_assistant(body: Question, user: User):
    return policies.ask(body.question, user, body.invoice_id)


app.include_router(api)
app.include_router(agent_api.router)
app.router.routes.extend(mcp_app.routes)
