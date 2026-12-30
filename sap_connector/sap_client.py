"""Small read-only client for SAP OData V2 services."""
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

SANDBOX_URL = "https://sandbox.api.sap.com/s4hanacloud/sap/opu/odata/sap"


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
        # Only GET is used, so repeating a failed call is safe.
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

    def read(self, entity, select, where=None, max_rows=1000):
        """Reads rows of one entity, for example 'API_BUSINESS_PARTNER/A_Supplier', and follows the pages."""
        url = f"{self.base_url}/{entity}"
        params = {"$format": "json", "$select": ",".join(select), "$top": str(max_rows)}
        if where:
            params["$filter"] = where
        rows = []
        while url and len(rows) < max_rows:
            answer = self.http.get(url, params=params, timeout=60)
            if answer.status_code in (401, 403):
                raise SapError(f"SAP refused access to {entity} ({answer.status_code}). Check the key or user.")
            if not answer.ok:
                raise SapError(f"SAP answered {answer.status_code} for {entity}: {answer.text[:300]}")
            data = answer.json()["d"]
            rows += data["results"]
            url, params = data.get("__next"), None
            # Never send the key to another host.
            if url and urlsplit(url)[:2] != urlsplit(self.base_url)[:2]:
                raise SapError("SAP returned a next page on a different host")
        return rows[:max_rows]


def any_of(field, values):
    """Builds an OData filter such as (Supplier eq '1' or Supplier eq '2')."""
    return "(" + " or ".join(f"{field} eq '" + str(v).replace("'", "''") + "'" for v in values) + ")"


def sap_date(value):
    """SAP OData V2 sends dates as /Date(milliseconds)/."""
    match = re.fullmatch(r"/Date\((-?\d+)(?:[+-]\d+)?\)/", value or "")
    return datetime.fromtimestamp(int(match[1]) / 1000, timezone.utc).date() if match else None
