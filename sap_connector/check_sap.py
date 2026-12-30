"""Tests the SAP connection: reads up to 3 rows of every entity the POC needs. Writes nothing.

Run:  python check_sap.py
"""
import sys

from extract import MAP
from sap_client import SapClient, SapError


def main():
    sap, failed = SapClient(), 0
    print(f"Mode {sap.mode}, address {sap.base_url}")
    for entity, _, columns in MAP.values():
        try:
            rows = sap.read(entity, columns.values(), max_rows=3)
            print(f"OK    {entity:58} {len(rows)} rows, first: {next(iter(rows[0].values())) if rows else '-'}")
        except (SapError, OSError, KeyError, ValueError) as error:
            failed += 1
            print(f"FAIL  {entity:58} {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
