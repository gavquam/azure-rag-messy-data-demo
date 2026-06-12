"""
normalize.py  -  Reconcile heterogeneous ERP CSV exports into ONE canonical schema.

    *** Operates on SYNTHETIC demo data only. ***

The six source systems (JDE, Oracle EBS, Oracle Fusion, SAP ECC, SAP S/4, APAC
spreadsheet) describe the SAME business concepts using DIFFERENT column names,
date formats, and units. This module maps each source's quirks into a single
canonical record so the rows become queryable alongside the unstructured email
and PDF content - and, crucially, every canonical record keeps a pointer back to
its origin (source_system + source_file + row_id) for full auditability.

Canonical record (one per CSV row):
    product, sku, region, country, distributor, quantity (float, normalized),
    unit (normalized: 'liters' or 'kg'), transaction_type, transaction_date (ISO),
    source_system, source_file, row_id, content (human-readable summary for search)

Unit normalization (volume -> liters, mass -> kg):
    1 US gallon = 3.78541 L ; 1 drum = 208 L ; 1 lb = 0.453592 kg
"""
from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
from typing import Optional

# --- Unit conversion factors -------------------------------------------------
GALLON_TO_L = 3.78541
DRUM_TO_L = 208.0
LB_TO_KG = 0.453592

VOLUME_UNITS = {"gal", "gallon", "gallons", "gll", "ga"}
LITER_UNITS = {"l", "liter", "liters", "litre", "litres"}
DRUM_UNITS = {"dr", "drum", "drums"}
MASS_KG_UNITS = {"kg"}
MASS_LB_UNITS = {"lb", "lbs", "pound", "pounds"}

# --- Canonical reference data (to reconcile messy aliases) -------------------
# Maps any known messy product token (name / SKU / JDE code / SAP code) -> (name, sku).
PRODUCT_LOOKUP = {}
_PRODUCTS = [
    ("HydraLube HD-150", "HL150", "HYDRLB-HD150", "HL-000150"),
    ("ThermoCoat TC-90", "TC090", "THRMCT-TC90", "TC-000090"),
    ("PolyResin PR-300", "PR300", "POLYRS-PR300", "PR-000300"),
    ("SolventX SX-20", "SX020", "SOLVTX-SX20", "SX-000020"),
    ("GreaseMax GM-5", "GM005", "GRSMAX-GM5", "GM-000005"),
    ("CoolFlow CF-72", "CF072", "COOLFL-CF72", "CF-000072"),
]
for _name, _sku, _jde, _sap in _PRODUCTS:
    for token in (_name, _sku, _jde, _sap):
        PRODUCT_LOOKUP[token.strip().upper()] = (_name, _sku)

# Distributor alias -> canonical name.
DISTRIBUTOR_LOOKUP = {}
_DISTRIBUTORS = {
    "Pacific Rim Distribution": ["Pacific Rim Distribution", "Pacific Rim Dist.", "PacRim Distributors", "Pac Rim Dist"],
    "Nordic Supply Co": ["Nordic Supply Co", "Nordic Supply Company", "Nordic Supply"],
    "Andes Logistics": ["Andes Logistics", "Andes Logistica", "Andes Log."],
    "Tokyo Marine Supply": ["Tokyo Marine Supply", "Tokyo Marine", "TMS KK"],
    "Lone Star Industrial": ["Lone Star Industrial", "LoneStar Ind.", "Lone Star Ind"],
    "Manila Bay Trading": ["Manila Bay Trading", "Manila Bay Trdg", "MB Trading"],
}
for _canon, _aliases in _DISTRIBUTORS.items():
    for _a in _aliases:
        DISTRIBUTOR_LOOKUP[_a.strip().upper()] = _canon

COUNTRY_TO_REGION = {}
_REGIONS = {
    "North America": ["USA", "Canada", "Mexico"],
    "EMEA": ["Germany", "Norway", "UAE"],
    "APAC": ["Philippines", "Japan", "Australia", "Singapore"],
    "LATAM": ["Brazil", "Chile", "Argentina"],
}
for _r, _cs in _REGIONS.items():
    for _c in _cs:
        COUNTRY_TO_REGION[_c.upper()] = _r


@dataclass
class CanonicalRecord:
    id: str
    content: str
    product: str
    sku: str
    region: str
    country: str
    distributor: str
    quantity: float
    unit: str
    transaction_type: str
    timestamp: str           # ISO 8601
    source_system: str
    file_name: str
    row_id: str
    source_type: str = "erp_csv"


# --- Helpers -----------------------------------------------------------------
def _canon_product(token: str) -> tuple[str, str]:
    if not token:
        return ("UNKNOWN", "UNKNOWN")
    return PRODUCT_LOOKUP.get(token.strip().upper(), (token.strip(), "UNKNOWN"))


def _canon_distributor(token: Optional[str]) -> str:
    if not token:
        return ""
    return DISTRIBUTOR_LOOKUP.get(token.strip().upper(), token.strip())


def _region_for(country: Optional[str]) -> str:
    if not country:
        return ""
    return COUNTRY_TO_REGION.get(country.strip().upper(), "")


def _normalize_quantity(qty: float, unit: str) -> tuple[float, str]:
    """Return (value, canonical_unit) where canonical_unit is 'liters' or 'kg'."""
    u = (unit or "").strip().lower()
    if u in VOLUME_UNITS:
        return (round(qty * GALLON_TO_L, 2), "liters")
    if u in DRUM_UNITS:
        return (round(qty * DRUM_TO_L, 2), "liters")
    if u in LITER_UNITS:
        return (round(qty, 2), "liters")
    if u in MASS_LB_UNITS:
        return (round(qty * LB_TO_KG, 2), "kg")
    if u in MASS_KG_UNITS:
        return (round(qty, 2), "kg")
    # Unknown unit: keep value, label so the messiness is visible/auditable.
    return (round(qty, 2), f"unknown:{unit}")


def _parse_julian(cyy_ddd: str) -> Optional[datetime]:
    """JD Edwards CYYDDD -> datetime (C=century flag, YY=year, DDD=day-of-year)."""
    s = str(cyy_ddd).strip()
    if len(s) < 5:
        return None
    try:
        cyy = int(s[:-3])
        ddd = int(s[-3:])
        year = 1900 + cyy
        return datetime(year, 1, 1) + timedelta(days=ddd - 1)
    except (ValueError, OverflowError):
        return None


def _parse_date(value: str, fmts: list[str]) -> str:
    """Try multiple formats; return ISO 8601 date (or original string if all fail)."""
    s = (value or "").strip()
    for fmt in fmts:
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return s  # leave messy value visible rather than dropping it


def _iso_or_passthrough(value: str) -> str:
    s = (value or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return s


def _summary(rec: dict) -> str:
    """Human-readable, search-friendly summary line embedded as `content`."""
    return (
        f"{rec['transaction_type']} | {rec['product']} (SKU {rec['sku']}) | "
        f"qty {rec['quantity']} {rec['unit']} | distributor {rec['distributor'] or 'n/a'} | "
        f"{rec['country'] or 'n/a'} ({rec['region'] or 'n/a'}) | date {rec['timestamp']} | "
        f"source {rec['source_system']} / {rec['file_name']} row {rec['row_id']}"
    )


# --- Per-source mappers ------------------------------------------------------
# Each mapper knows ONE system's schema and returns a list of CanonicalRecord.
def _mk(system: str, file_name: str, row_idx: int, **fields) -> CanonicalRecord:
    rid = str(row_idx)
    # Azure AI Search document keys may only contain letters, digits, _, -, =.
    # Source systems like "SAP S/4HANA" or "APAC Spreadsheet (email-driven)"
    # contain /, (), and spaces, so collapse anything else to underscore.
    raw_key = f"{system}-{os.path.splitext(file_name)[0]}-{rid}"
    safe_key = re.sub(r"[^A-Za-z0-9_\-=]", "_", raw_key)
    base = dict(
        id=safe_key,
        source_system=system, file_name=file_name, row_id=rid, **fields,
    )
    base["content"] = _summary(base)
    return CanonicalRecord(**base)


def map_jde(path: str) -> list[CanonicalRecord]:
    system, fname = "JD Edwards (legacy)", os.path.basename(path)
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for i, r in enumerate(csv.DictReader(f)):
            name, sku = _canon_product(r.get("LITM") or r.get("ITM"))
            qty, unit = _normalize_quantity(float(r["QOH"]), r.get("UM", ""))
            d = _parse_julian(r.get("UPMJ", ""))
            out.append(_mk(system, fname, i, product=name, sku=sku, region="", country="",
                           distributor="", quantity=qty, unit=unit, transaction_type="inventory",
                           timestamp=d.date().isoformat() if d else r.get("UPMJ", "")))
    return out


def map_oracle_ebs(path: str) -> list[CanonicalRecord]:
    system, fname = "Oracle EBS R11", os.path.basename(path)
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for i, r in enumerate(csv.DictReader(f)):
            name, sku = _canon_product(r.get("ITEM_SKU"))
            qty, unit = _normalize_quantity(float(r["ORDERED_QUANTITY"]), r.get("UOM_CODE", ""))
            country = r.get("SHIP_TO_COUNTRY", "")
            out.append(_mk(system, fname, i, product=name, sku=sku,
                           region=_region_for(country), country=country,
                           distributor=_canon_distributor(r.get("DISTRIBUTOR")),
                           quantity=qty, unit=unit, transaction_type="sell_in",
                           timestamp=_parse_date(r.get("ORDER_DATE", ""), ["%d-%b-%Y", "%d-%B-%Y"])))
    return out


def map_oracle_fusion(path: str) -> list[CanonicalRecord]:
    system, fname = "Oracle Fusion R12", os.path.basename(path)
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for i, r in enumerate(csv.DictReader(f)):
            name, sku = _canon_product(r.get("ItemNumber"))
            qty, unit = _normalize_quantity(float(r["SoldQty"]), r.get("UnitOfMeasure", ""))
            country = r.get("Country", "")
            out.append(_mk(system, fname, i, product=name, sku=sku,
                           region=_region_for(country), country=country,
                           distributor=_canon_distributor(r.get("CustomerName")),
                           quantity=qty, unit=unit, transaction_type="sell_out",
                           timestamp=_parse_date(r.get("TransactionDate", ""), ["%Y-%m-%d"])))
    return out


def map_sap_ecc(path: str) -> list[CanonicalRecord]:
    system, fname = "SAP ECC", os.path.basename(path)
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for i, r in enumerate(csv.DictReader(f)):
            name, sku = _canon_product(r.get("MATNR"))
            qty, unit = _normalize_quantity(float(r["MENGE"]), r.get("MEINS", ""))
            country = r.get("LAND1", "")
            out.append(_mk(system, fname, i, product=name, sku=sku,
                           region=_region_for(country), country=country,
                           distributor=_canon_distributor(r.get("NAME1")),
                           quantity=qty, unit=unit, transaction_type="order",
                           timestamp=_parse_date(r.get("ERDAT", ""), ["%Y%m%d"])))
    return out


def map_sap_s4(path: str) -> list[CanonicalRecord]:
    system, fname = "SAP S/4HANA", os.path.basename(path)
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for i, r in enumerate(csv.DictReader(f)):
            name, sku = _canon_product(r.get("Material"))
            qty, unit = _normalize_quantity(float(r["Quantity"]), r.get("BaseUnit", ""))
            out.append(_mk(system, fname, i, product=name, sku=sku, region="", country="",
                           distributor="", quantity=qty, unit=unit, transaction_type="inventory",
                           timestamp=_iso_or_passthrough(r.get("PostingDate", ""))))
    return out


def map_apac(path: str) -> list[CanonicalRecord]:
    system, fname = "APAC Spreadsheet (email-driven)", os.path.basename(path)
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for i, r in enumerate(csv.DictReader(f)):
            name, sku = _canon_product(r.get("Product"))
            qty, unit = _normalize_quantity(float(r["Qty"]), r.get("Units", ""))
            country = r.get("Country", "")
            out.append(_mk(system, fname, i, product=name, sku=sku,
                           region=_region_for(country), country=country,
                           distributor=_canon_distributor(r.get("Distributor")),
                           quantity=qty, unit=unit, transaction_type="order",
                           timestamp=_parse_date(r.get("Date", ""), ["%d/%m/%Y"])))
    return out


# Map each known CSV filename to its mapper.
MAPPERS = {
    "jde_inventory.csv": map_jde,
    "oracle_ebs_sellin.csv": map_oracle_ebs,
    "oracle_fusion_sellout.csv": map_oracle_fusion,
    "sap_ecc_orders.csv": map_sap_ecc,
    "sap_s4_inventory.csv": map_sap_s4,
    "apac_spreadsheet_export.csv": map_apac,
}


def normalize_directory(csv_dir: str) -> list[dict]:
    """Normalize every known CSV in csv_dir into a flat list of canonical dicts."""
    records: list[CanonicalRecord] = []
    for fname, mapper in MAPPERS.items():
        path = os.path.join(csv_dir, fname)
        if os.path.exists(path):
            mapped = mapper(path)
            records.extend(mapped)
            print(f"  normalized {len(mapped):>3} rows from {fname}")
        else:
            print(f"  WARNING: missing {fname} (run data/generate_data.py first)")
    return [asdict(r) for r in records]


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    default_dir = os.path.join(here, "..", "data", "generated", "csvs")
    recs = normalize_directory(os.path.normpath(default_dir))
    print(f"\nTotal canonical records: {len(recs)}")
    if recs:
        print("Sample:", recs[0]["content"])
