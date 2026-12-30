"""Stands in for SAP while no trial system is available.

It answers the same addresses, with the same field names and JSON shape as SAP OData V2, from test_data/sap.
It supports only what the connector uses: $filter with eq/and/or, $select, $top, $skip and paging.
Start:  uvicorn simulator:app --port 8020
"""
import json
import os
import re
import secrets
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request

DATA = Path(os.environ.get("SAP_TEST_DATA", Path(__file__).resolve().parents[1] / "test_data/sap/sap_odata.json"))
PAGE_SIZE = int(os.environ.get("SIMULATOR_PAGE_SIZE", "5"))   # small, so that paging is really used
API_KEY = os.environ.get("SAP_API_KEY", "")
if not API_KEY:
    raise RuntimeError("SAP_API_KEY is not set")

app = FastAPI(title="SAP OData simulator", docs_url=None, redoc_url=None)
ENTITIES = json.loads(DATA.read_text())
TERM = re.compile(r"(\w+) eq '((?:[^']|'')*)'")


def matches(row, text):
    """Evaluates filters such as: CompanyCode eq 'DE01' and (Supplier eq '1' or Supplier eq '2')."""
    for group in text.split(" and "):
        terms = group.strip().removeprefix("(").removesuffix(")").split(" or ")
        parsed = [TERM.fullmatch(t.strip()) for t in terms]
        if not all(parsed):
            raise HTTPException(400, f"Filter is not supported by the simulator: {group}")
        for p in parsed:
            if p[1] not in row:
                raise HTTPException(400, f"Unknown field {p[1]}")
        if not any(row[p[1]] == p[2].replace("''", "'") for p in parsed):
            return False
    return True


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/sap/opu/odata/sap/{service}/{entity}")
def read(service: str, entity: str, request: Request):
    if not secrets.compare_digest(request.headers.get("APIKey", "").encode(), API_KEY.encode()):
        raise HTTPException(401, "Invalid API key")
    rows = ENTITIES.get(f"{service}/{entity}")
    if rows is None:
        raise HTTPException(404, "Unknown entity")
    q = request.query_params
    if q.get("$filter"):
        rows = [r for r in rows if matches(r, q["$filter"])]
    skip, top = int(q.get("$skip", 0)), int(q.get("$top", 1000))
    page = rows[skip:skip + min(top, PAGE_SIZE)]
    fields = q["$select"].split(",") if q.get("$select") else None
    if fields and rows and (unknown := set(fields) - set(rows[0])):
        raise HTTPException(400, f"Unknown fields {sorted(unknown)}")
    data = {"results": [{f: r[f] for f in fields or r} for r in page]}
    if top > PAGE_SIZE and skip + PAGE_SIZE < len(rows):
        data["__next"] = str(request.url.include_query_params(**{"$skip": skip + PAGE_SIZE, "$top": top - PAGE_SIZE}))
    return {"d": data}
