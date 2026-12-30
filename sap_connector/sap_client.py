"""Small client for SAP OData V2 and V4 services. It writes only to the simulator."""
import os
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from urllib.parse import urljoin, urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

SANDBOX_URL = "https://sandbox.api.sap.com/s4hanacloud"
V2_PATH = "sap/opu/odata/sap"
# OData V4 services have a longer address. All services that are not listed here are V2.
V4_PATHS = {"API_PURCHASEORDER_2": "sap/opu/odata4/sap/api_purchaseorder_2/srvd_a2x/sap/purchaseorder/0001"}


class SapError(RuntimeError):
    pass


class SapClient:
    def __init__(self, mode=None, base_url=None):
        self.mode = mode or os.environ.get("SAP_MODE", "simulator")
        self.base_url = (base_url or os.environ.get("SAP_BASE_URL") or (SANDBOX_URL if self.mode == "sandbox" else "")).rstrip("/")
        if not self.base_url:
            raise SapError("SAP_BASE_URL is not set")
        self.http = requests.Session()
        self.http.headers["Accept"] = "application/json"
        # Only GET is repeated after a failure. A repeated POST could create a second document.
        retry = Retry(total=4, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=("GET",))
        self.http.mount("https://", HTTPAdapter(max_retries=retry))
        self.http.mount("http://", HTTPAdapter(max_retries=retry))
        if self.mode in ("sandbox", "simulator"):
            self.http.headers["APIKey"] = self._need("SAP_API_KEY")
        elif self.mode == "s4":
            if not self.base_url.startswith("https://"):
                raise SapError("A real SAP system needs an https address")
            self.http.auth = (self._need("SAP_USER"), self._need("SAP_PASSWORD"))
        else:
            raise SapError(f"Unknown SAP_MODE {self.mode!r}: use sandbox, simulator or s4")

    @staticmethod
    def _need(name):
        value = os.environ.get(name)
        if not value:
            raise SapError(f"{name} is not set")
        return value

    def _address(self, entity):
        service, name = entity.split("/")
        v4 = service in V4_PATHS
        return f"{self.base_url}/{V4_PATHS[service] if v4 else f'{V2_PATH}/{service}'}/{name}", v4

    def create(self, entity, body):
        """Creates one record with OData V2, the way SAP expects it: fetch a CSRF token first, then POST."""
        if self.mode != "simulator":
            raise SapError("This POC posts only to the simulator. The sandbox is read only and real systems are switched off here.")
        url, _ = self._address(entity)
        token = self.http.get(url, params={"$top": "1"}, headers={"X-CSRF-Token": "Fetch"}, timeout=60).headers.get("X-CSRF-Token", "")
        answer = self.http.post(url, json=body, headers={"X-CSRF-Token": token}, timeout=60)
        if not answer.ok:
            raise SapError(f"SAP answered {answer.status_code} for {entity}: {answer.text[:300]}")
        return answer.json()["d"]

    def read(self, entity, select, where=None, max_rows=1000):
        """Reads rows of one entity, for example 'API_BUSINESS_PARTNER/A_Supplier', and follows the pages."""
        url, v4 = self._address(entity)
        params = {"$select": ",".join(select), "$top": str(max_rows)}
        if not v4:
            params["$format"] = "json"
        if where:
            params["$filter"] = where
        rows = []
        while url and len(rows) < max_rows:
            answer = self.http.get(url, params=params, timeout=60)
            if answer.status_code in (401, 403):
                raise SapError(f"SAP refused access to {entity} ({answer.status_code}). Check the key or user.")
            if not answer.ok:
                raise SapError(f"SAP answered {answer.status_code} for {entity}: {answer.text[:300]}")
            data = answer.json(parse_float=Decimal)     # Decimal keeps amounts exact
            data = data if v4 else data["d"]
            rows += data["value" if v4 else "results"]
            link = data.get("@odata.nextLink" if v4 else "__next")
            url, params = link and urljoin(url, link), None
            # Never send the key to another host.
            if url and urlsplit(url)[:2] != urlsplit(self.base_url)[:2]:
                raise SapError("SAP returned a next page on a different host")
        return rows[:max_rows]


def any_of(field, values):
    """Builds an OData filter such as (Supplier eq '1' or Supplier eq '2')."""
    return "(" + " or ".join(f"{field} eq '" + str(v).replace("'", "''") + "'" for v in values) + ")"


def sap_date(value):
    """OData V2 sends dates as /Date(milliseconds)/, V4 as 2026-10-05."""
    if re.fullmatch(r"\d{4}-\d\d-\d\d", value or ""):
        return date.fromisoformat(value)
    match = re.fullmatch(r"/Date\((-?\d+)(?:[+-]\d+)?\)/", value or "")
    return datetime.fromtimestamp(int(match[1]) / 1000, timezone.utc).date() if match else None
