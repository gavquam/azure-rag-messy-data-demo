# =============================================================================
# generate_data.py  -  Deterministic SYNTHETIC supply-chain data generator.
#
#   *** ALL DATA PRODUCED BY THIS SCRIPT IS SYNTHETIC AND FOR DEMO USE ONLY. ***
#   *** It does not represent any real company, product, person, or event.  ***
#
# Produces three kinds of deliberately MESSY data under data/generated/:
#   emails/  ~20 unstructured supply-chain emails (.txt/.eml), inconsistent formats
#   pdfs/    ~6  image-only (scan-style) PDFs  -> genuinely require OCR (Doc Intel)
#   csvs/    ~6  heterogeneous ERP exports (JDE/Oracle/SAP/APAC) - same business
#               concepts, DIFFERENT column names, date formats, and units.
#
# A fixed random seed makes the output fully reproducible across machines, so the
# demo's sample questions always have the same verifiable answers.
# =============================================================================
import os
import random
import textwrap
from datetime import datetime, timedelta

from PIL import Image, ImageDraw, ImageFont, ImageFilter

SEED = 42
random.seed(SEED)

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "generated")
EMAIL_DIR = os.path.join(OUT, "emails")
PDF_DIR = os.path.join(OUT, "pdfs")
CSV_DIR = os.path.join(OUT, "csvs")

SYNTHETIC_BANNER = "SYNTHETIC DEMO DATA - NOT REAL - generated for the Azure AI demo"

# ---------------------------------------------------------------------------
# Shared "ground truth" - canonical entities expressed MESSILY across sources.
# ---------------------------------------------------------------------------
# Each product: canonical name, SKU, and the messy aliases different systems use.
PRODUCTS = [
    {"name": "HydraLube HD-150", "sku": "HL150", "jde": "HYDRLB-HD150", "sap": "HL-000150",
     "desc": "Hydraulic lubricant, heavy duty"},
    {"name": "ThermoCoat TC-90", "sku": "TC090", "jde": "THRMCT-TC90", "sap": "TC-000090",
     "desc": "Thermal protective coating"},
    {"name": "PolyResin PR-300", "sku": "PR300", "jde": "POLYRS-PR300", "sap": "PR-000300",
     "desc": "Industrial polymer resin"},
    {"name": "SolventX SX-20", "sku": "SX020", "jde": "SOLVTX-SX20", "sap": "SX-000020",
     "desc": "Degreasing solvent"},
    {"name": "GreaseMax GM-5", "sku": "GM005", "jde": "GRSMAX-GM5", "sap": "GM-000005",
     "desc": "High-temp bearing grease"},
    {"name": "CoolFlow CF-72", "sku": "CF072", "jde": "COOLFL-CF72", "sap": "CF-000072",
     "desc": "Coolant concentrate"},
]

# Distributors with inconsistent spellings/abbreviations across systems.
DISTRIBUTORS = [
    {"canonical": "Pacific Rim Distribution",
     "aliases": ["Pacific Rim Distribution", "Pacific Rim Dist.", "PacRim Distributors", "Pac Rim Dist"]},
    {"canonical": "Nordic Supply Co",
     "aliases": ["Nordic Supply Co", "Nordic Supply Company", "Nordic Supply"]},
    {"canonical": "Andes Logistics",
     "aliases": ["Andes Logistics", "Andes Logistica", "Andes Log."]},
    {"canonical": "Tokyo Marine Supply",
     "aliases": ["Tokyo Marine Supply", "Tokyo Marine", "TMS KK"]},
    {"canonical": "Lone Star Industrial",
     "aliases": ["Lone Star Industrial", "LoneStar Ind.", "Lone Star Ind"]},
    {"canonical": "Manila Bay Trading",
     "aliases": ["Manila Bay Trading", "Manila Bay Trdg", "MB Trading"]},
]

REGIONS = {
    "North America": ["USA", "Canada", "Mexico"],
    "EMEA": ["Germany", "Norway", "UAE"],
    "APAC": ["Philippines", "Japan", "Australia", "Singapore"],
    "LATAM": ["Brazil", "Chile", "Argentina"],
}
COUNTRY_TO_REGION = {c: r for r, cs in REGIONS.items() for c in cs}

UNIT_VOLUME_ALIASES = ["gallons", "gal", "GAL", "liters", "L", "litres", "drums"]
UNIT_MASS_ALIASES = ["KG", "kg", "LB", "lbs", "pounds"]

BASE_DATE = datetime(2026, 4, 1)


def _rand_date(max_back_days=120):
    return BASE_DATE - timedelta(days=random.randint(0, max_back_days))


def _alias(distributor):
    return random.choice(distributor["aliases"])


def ensure_dirs():
    for d in (EMAIL_DIR, PDF_DIR, CSV_DIR):
        os.makedirs(d, exist_ok=True)


# ===========================================================================
# 1) EMAILS  (unstructured)  -  reschedules, shortages, APAC "gallons by Friday"
# ===========================================================================
def generate_emails():
    senders = [
        ("Maria Santos", "maria.santos@contoso-apac.example"),
        ("Ken Tanaka", "k.tanaka@contoso-apac.example"),
        ("Olivia Berg", "olivia.berg@contoso-emea.example"),
        ("Raj Patel", "raj.patel@contoso-na.example"),
        ("Sofia Alvarez", "sofia.alvarez@contoso-latam.example"),
    ]
    recipients = [
        ("Supply Planning", "planning@contoso.example"),
        ("Logistics Desk", "logistics@contoso.example"),
        ("Regional Ops", "ops@contoso.example"),
    ]

    # (subject, body-template) pairs - intentionally varied / inconsistent.
    templates = [
        ("URGENT: {qty} {unit} of {product} needed in {country} by Friday",
         "Hi team,\n\nWe are short on {product} ({sku}) for {distributor} in {country}. "
         "Customer needs {qty} {unit} delivered by Friday or the line stops. "
         "Current on-hand looks wrong in the system again. Can logistics confirm a truck?\n\n"
         "Please treat as priority.\n\nThanks,\n{sender_name}\n{sender_email}"),
        ("RE: RE: Fwd: reschedule {product} shipment",
         ">> moving the {product} order for {distributor} from week 14 to week 16\n"
         ">> qty was {qty} {unit}\n>\n> Confirmed on our side. Note the {country} port is "
         "congested so expect delays.\n\nLooping in planning - the spreadsheet still shows the "
         "old date. We really need one source of truth here.\n\n- {sender_name}"),
        ("Shortage alert {product} - {region}",
         "Heads up,\n\n{distributor} flagged a shortage of {product}. They ordered {qty} {unit} "
         "but we can only ship {half} {unit} this week. Remainder ETA next month. "
         "Date format on their PO was DD/MM so double-check: {date}.\n\nRegards,\n{sender_name}"),
        ("quick q on {product} units",
         "hey - the {country} export sheet lists {product} in {unit}, but JDE has it in drums. "
         "1 drum = ~208 L if that helps. {distributor} order was {qty} {unit}. "
         "can someone normalize before we report sell-out? thx {sender_name}"),
        ("Packing slip mismatch - {product}",
         "Team,\n\nThe packing slip for {distributor} ({country}) says {qty} {unit} of {product} "
         "but the SAP order shows a different number. Attaching the scan for reference. "
         "We need the audit trail to match.\n\nBest,\n{sender_name}"),
    ]

    count = 0
    for i in range(20):
        sender = random.choice(senders)
        recipient = random.choice(recipients)
        product = random.choice(PRODUCTS)
        distributor = random.choice(DISTRIBUTORS)
        region = random.choice(list(REGIONS.keys()))
        country = random.choice(REGIONS[region])
        unit = random.choice(UNIT_VOLUME_ALIASES)
        qty = random.choice([120, 250, 480, 75, 1000, 36, 600])
        subject_t, body_t = random.choice(templates)
        date = _rand_date()

        fields = {
            "product": product["name"], "sku": product["sku"],
            "distributor": _alias(distributor), "region": region, "country": country,
            "unit": unit, "qty": qty, "half": qty // 2,
            "sender_name": sender[0], "sender_email": sender[1],
            "date": date.strftime("%d/%m/%Y"),
        }
        subject = subject_t.format(**fields)
        body = body_t.format(**fields)

        # Mix .eml (with headers) and .txt (body only) to vary the formats.
        as_eml = (i % 2 == 0)
        ext = "eml" if as_eml else "txt"
        fname = os.path.join(EMAIL_DIR, f"email_{i:02d}.{ext}")
        with open(fname, "w", encoding="utf-8") as f:
            if as_eml:
                f.write(f"From: {sender[0]} <{sender[1]}>\n")
                f.write(f"To: {recipient[0]} <{recipient[1]}>\n")
                f.write(f"Date: {date.strftime('%a, %d %b %Y %H:%M:%S +0000')}\n")
                f.write(f"Subject: {subject}\n")
                f.write("Content-Type: text/plain; charset=utf-8\n")
                f.write(f"X-Synthetic-Notice: {SYNTHETIC_BANNER}\n\n")
            else:
                f.write(f"[{SYNTHETIC_BANNER}]\n")
                f.write(f"Subject: {subject}\n\n")
            f.write(body + "\n")
        count += 1
    print(f"  emails: wrote {count} files to {EMAIL_DIR}")


# ===========================================================================
# 2) SCANNED-STYLE PDFs  -  image-only, so OCR (Document Intelligence) is needed
# ===========================================================================
def _load_font(size):
    for path in (
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/Arial.ttf",
    ):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _render_scan(lines, filename, title):
    """Render text lines onto a white 'page', add scan-like noise + slight skew,
    and save as an IMAGE-ONLY PDF (no text layer) so OCR is genuinely required."""
    W, H = 1000, 1300
    img = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(img)
    title_font = _load_font(34)
    body_font = _load_font(24)

    draw.text((60, 50), title, fill="black", font=title_font)
    draw.line((60, 100, W - 60, 100), fill="black", width=2)
    y = 140
    for line in lines:
        draw.text((60, y), line, fill=(20, 20, 20), font=body_font)
        y += 40
    draw.text((60, H - 80), f"// {SYNTHETIC_BANNER}", fill=(90, 90, 90), font=_load_font(18))

    # Simulate a scan: light blur, sensor noise, and a small rotation.
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    noise = Image.effect_noise((W, H), 18).convert("L")
    img = Image.composite(img, Image.new("RGB", (W, H), "white"), noise.point(lambda p: 255 - p // 6))
    img = img.rotate(random.uniform(-1.2, 1.2), expand=False, fillcolor="white")
    img.convert("RGB").save(filename, "PDF", resolution=150.0)


def generate_pdfs():
    docs = []

    # Purchase orders (3)
    for i in range(3):
        product = PRODUCTS[i % len(PRODUCTS)]
        distributor = random.choice(DISTRIBUTORS)
        country = random.choice(REGIONS["APAC"])
        qty = random.choice([200, 480, 96, 360])
        unit = random.choice(["drums", "gallons", "liters"])
        date = _rand_date()
        po = f"PO-{random.randint(10000, 99999)}"
        lines = [
            f"Purchase Order: {po}",
            f"Date: {date.strftime('%B %d, %Y')}",
            f"Supplier: Contoso Industrial Chemicals",
            f"Bill To: {_alias(distributor)}",
            f"Ship To: {country} Distribution Center",
            "",
            "Line  Item                 Qty    Unit",
            f"1     {product['name']:<18} {qty:<6} {unit}",
            f"      SKU: {product['sku']}",
            "",
            f"Notes: Deliver to {country} port. Confirm by fax.",
        ]
        f = os.path.join(PDF_DIR, f"purchase_order_{i:02d}.pdf")
        _render_scan(lines, f, "PURCHASE ORDER")
        docs.append(f)

    # Packing slips (2)
    for i in range(2):
        product = PRODUCTS[(i + 3) % len(PRODUCTS)]
        distributor = random.choice(DISTRIBUTORS)
        country = random.choice(REGIONS["APAC"] + REGIONS["EMEA"])
        qty = random.choice([150, 72, 300])
        date = _rand_date()
        lines = [
            f"Packing Slip #{random.randint(1000, 9999)}",
            f"Ship Date: {date.strftime('%d/%m/%Y')}",
            f"Consignee: {_alias(distributor)}",
            f"Destination: {country}",
            "",
            "Contents:",
            f"  - {product['name']} (SKU {product['sku']})",
            f"  - Quantity shipped: {qty} drums",
            f"  - Gross weight: {qty * 210} KG",
            "",
            "Received by: ____________________",
        ]
        f = os.path.join(PDF_DIR, f"packing_slip_{i:02d}.pdf")
        _render_scan(lines, f, "PACKING SLIP")
        docs.append(f)

    # Faxed memo (1)
    product = random.choice(PRODUCTS)
    country = "Philippines"
    lines = [
        "FAX TRANSMISSION",
        "To: Supply Planning",
        "From: Manila Bay Trading",
        f"Re: Urgent {product['name']} requirement",
        "",
        f"We urgently need 480 gallons of {product['name']}",
        f"({product['sku']}) delivered to {country} by Friday.",
        "Current stock is depleted. Please expedite.",
        "Our PO will follow. This is time critical.",
        "",
        "Pages: 1 of 1",
    ]
    f = os.path.join(PDF_DIR, "fax_memo_00.pdf")
    _render_scan(lines, f, "FAX")
    docs.append(f)

    print(f"  pdfs: wrote {len(docs)} image-only (OCR-required) files to {PDF_DIR}")


# ===========================================================================
# 3) HETEROGENEOUS ERP CSVs  -  same concepts, different schemas/units/dates
# ===========================================================================
def _w(path, header, rows):
    import csv
    with open(path, "w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh)
        wr.writerow(header)
        wr.writerows(rows)


def _julian(d):
    # JD Edwards Julian date (CYYDDD): century-year + day-of-year.
    cyy = (d.year - 1900)
    return f"{cyy}{d.timetuple().tm_yday:03d}"


def generate_csvs():
    # -- System 1: JD Edwards inventory (Julian dates, drums, JDE item codes) --
    rows = []
    for _ in range(40):
        p = random.choice(PRODUCTS)
        d = _rand_date()
        rows.append([p["jde"], p["sku"], p["desc"], random.randint(5, 400),
                     random.choice(["DR", "GA"]), random.choice(["MCU100", "MCU200"]), _julian(d)])
    _w(os.path.join(CSV_DIR, "jde_inventory.csv"),
       ["ITM", "LITM", "DSC1", "QOH", "UM", "MCU", "UPMJ"], rows)

    # -- System 2: Oracle EBS R11 sell-in (DD-MON-YYYY, gallons, numeric item id) --
    rows = []
    for _ in range(40):
        p = random.choice(PRODUCTS)
        d = _rand_date()
        dist = random.choice(DISTRIBUTORS)
        country = random.choice(sum(REGIONS.values(), []))
        rows.append([random.randint(100000, 999999), p["desc"], p["sku"],
                     random.randint(50, 900), "GAL", _alias(dist), country,
                     d.strftime("%d-%b-%Y").upper()])
    _w(os.path.join(CSV_DIR, "oracle_ebs_sellin.csv"),
       ["INVENTORY_ITEM_ID", "ITEM_DESCRIPTION", "ITEM_SKU", "ORDERED_QUANTITY",
        "UOM_CODE", "DISTRIBUTOR", "SHIP_TO_COUNTRY", "ORDER_DATE"], rows)

    # -- System 3: Oracle Fusion R12 sell-out (ISO date, liters, camelCase) --
    rows = []
    for _ in range(40):
        p = random.choice(PRODUCTS)
        d = _rand_date()
        dist = random.choice(DISTRIBUTORS)
        country = random.choice(sum(REGIONS.values(), []))
        rows.append([p["sku"], p["name"], random.randint(100, 3000), "L",
                     _alias(dist), country, d.strftime("%Y-%m-%d")])
    _w(os.path.join(CSV_DIR, "oracle_fusion_sellout.csv"),
       ["ItemNumber", "ItemDesc", "SoldQty", "UnitOfMeasure",
        "CustomerName", "Country", "TransactionDate"], rows)

    # -- System 4: SAP ECC distributor orders (YYYYMMDD, KG/L, SAP MATNR) --
    rows = []
    for _ in range(40):
        p = random.choice(PRODUCTS)
        d = _rand_date()
        dist = random.choice(DISTRIBUTORS)
        country = random.choice(sum(REGIONS.values(), []))
        rows.append([p["sap"], p["desc"], random.randint(10, 500),
                     random.choice(["L", "KG", "GLL"]), f"{random.randint(10000,99999)}",
                     _alias(dist), random.choice(["1010", "2020", "3030"]),
                     country, d.strftime("%Y%m%d")])
    _w(os.path.join(CSV_DIR, "sap_ecc_orders.csv"),
       ["MATNR", "MAKTX", "MENGE", "MEINS", "KUNNR", "NAME1", "WERKS", "LAND1", "ERDAT"], rows)

    # -- System 5: SAP S/4HANA inventory (ISO datetime, base unit, English headers) --
    rows = []
    for _ in range(40):
        p = random.choice(PRODUCTS)
        d = _rand_date()
        rows.append([p["sap"], p["desc"], random.randint(5, 350),
                     random.choice(["L", "KG"]), random.choice(["PLNT01", "PLNT02"]),
                     d.strftime("%Y-%m-%dT%H:%M:%S")])
    _w(os.path.join(CSV_DIR, "sap_s4_inventory.csv"),
       ["Material", "MaterialDescription", "Quantity", "BaseUnit", "Plant", "PostingDate"], rows)

    # -- System 6: APAC spreadsheet export (DD/MM/YYYY, mixed units, messy names) --
    rows = []
    for _ in range(40):
        p = random.choice(PRODUCTS)
        d = _rand_date()
        dist = random.choice(DISTRIBUTORS)
        country = random.choice(REGIONS["APAC"])
        rows.append([p["name"], p["desc"], random.randint(20, 800),
                     random.choice(["gallons", "liters", "drums", "gal"]),
                     country, _alias(dist), d.strftime("%d/%m/%Y")])
    _w(os.path.join(CSV_DIR, "apac_spreadsheet_export.csv"),
       ["Product", "Description", "Qty", "Units", "Country", "Distributor", "Date"], rows)

    print(f"  csvs: wrote 6 heterogeneous ERP exports to {CSV_DIR}")


def main():
    print(f"[generate_data] {SYNTHETIC_BANNER}")
    ensure_dirs()
    generate_emails()
    generate_pdfs()
    generate_csvs()
    print("[generate_data] done. All output is synthetic and for demo only.")


if __name__ == "__main__":
    main()
