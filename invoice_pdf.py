"""
Nodikar Paints - invoice and receipt PDFs (no VAT breakdown, logo header + faint logo watermark).

    pdf_bytes = build_document_pdf(doc, logo_path="logo.png")

doc = {
    "kind":        "INVOICE" or "RECEIPT",
    "number":      "INV/11/28/000008",
    "date":        datetime.date,
    "buyer":       "Name of the buyer",
    "order_no":    "",            # Buyer's Order No.
    "consignee":   "",
    "destination": "",
    "items":       [{"description": "Flat Bucket (20L)", "qty": 2, "rate": 65000, "per": "Pcs"}, ...],
    "amount_paid": 0.0,           # used by receipts
}
"""
import io
import os
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (HRFlowable, Image, KeepTogether, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

BRAND = colors.HexColor("#8E1B5F")      # Nodikar purple
INK = colors.HexColor("#111827")
MUTED = colors.HexColor("#6B7280")
LINE = colors.HexColor("#D1D5DB")
GREEN = colors.HexColor("#047857")
AMBER = colors.HexColor("#B45309")

COMPANY = {
    "name": "NODIKAR PAINTS (U) LIMITED",
    "tagline": "For Interior and Exterior paints",
    "address": "Kirinya Road, Kalogoyi Stage, next to National Water &amp; Sewage Corporation",
    "phones": "+256 751 478240  |  +256 781 580177",
    "email": "nodikarpaints@gmail.com",
    "signatory": "for Nodikar Paints Uganda Limited",
}

PAGE_W, PAGE_H = A4
MARGIN = 14 * mm
CONTENT_W = PAGE_W - 2 * MARGIN
MIN_ROWS = 15  # empty ruled lines are added so a short invoice still looks like a proper form


# ------------------------------------------------------------------ numbers
_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_1000(n):
    words = []
    if n >= 100:
        words += [_ONES[n // 100], "Hundred"]
        n %= 100
    if n >= 20:
        words.append(_TENS[n // 10])
        n %= 10
    if n:
        words.append(_ONES[n])
    return " ".join(words)


def number_to_words(n):
    n = int(n)
    if n == 0:
        return "Zero"
    parts = []
    for size, name in ((10 ** 9, "Billion"), (10 ** 6, "Million"), (10 ** 3, "Thousand")):
        if n >= size:
            parts += [_below_1000(n // size), name]
            n %= size
    if n:
        parts.append(_below_1000(n))
    return " ".join(parts)


def amount_in_words(amount):
    """1085000 -> 'One Million Eighty Five Thousand Shillings Only'"""
    amount = round(float(amount or 0), 2)
    whole = int(amount)
    cents = int(round((amount - whole) * 100))
    if cents == 100:
        whole, cents = whole + 1, 0
    text = f"{number_to_words(whole)} Shillings"
    if cents:
        text += f" and {number_to_words(cents)} Cents"
    return text + " Only"


def money(x):
    return f"{float(x or 0):,.2f}"


def qty_text(q, per="Pcs"):
    q = float(q or 0)
    return f"{int(q) if q == int(q) else q:g} {per}"


# ------------------------------------------------------------------ styles
def _style(name, **kw):
    base = dict(fontName="Helvetica", fontSize=9, leading=12, textColor=INK)
    base.update(kw)
    return ParagraphStyle(name, **base)


def _p(text, style):
    return Paragraph(escape(str(text)) if text is not None else "", style)


# ------------------------------------------------------------------ logo + watermark
def _logo_flowable(logo_path, max_h=24 * mm, max_w=58 * mm):
    if not logo_path or not os.path.exists(logo_path):
        return None, 0
    w, h = ImageReader(logo_path).getSize()
    scale = min(max_h / h, max_w / w)
    return Image(logo_path, width=w * scale, height=h * scale), w * scale


def _watermark(logo_path, alpha=0.09, width=125 * mm):
    """Faint copy of the logo (pre-faded, so it never hides the text on top of it)."""
    if not logo_path or not os.path.exists(logo_path):
        return None
    img = PILImage.open(logo_path).convert("RGBA")
    r, g, b, a = img.split()
    img.putalpha(a.point(lambda v: int(v * alpha)))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    ratio = img.height / img.width
    w = width
    h = w * ratio
    if h > 150 * mm:
        h = 150 * mm
        w = h / ratio
    return ImageReader(buf), w, h


# ------------------------------------------------------------------ the document
def build_document_pdf(doc, logo_path=None, company=None):
    co = dict(COMPANY)
    co.update(company or {})
    kind = (doc.get("kind") or "INVOICE").upper()
    is_receipt = kind == "RECEIPT"
    items = doc.get("items") or []
    total = sum(float(i["qty"]) * float(i["rate"]) for i in items)
    total_qty = sum(float(i["qty"]) for i in items)
    paid = min(float(doc.get("amount_paid") or 0), total) if is_receipt else 0.0
    balance = total - paid
    doc_date = doc.get("date")
    date_text = doc_date.strftime("%d %b %Y") if doc_date else ""

    wm = _watermark(logo_path)
    st_label = _style("label", fontSize=7.5, leading=10, textColor=MUTED)
    st_value = _style("value", fontName="Helvetica-Bold", fontSize=9.5, leading=12)
    story = []

    # ---- header: logo | company details | document title
    logo, logo_w = _logo_flowable(logo_path)
    left_w = (logo_w + 5 * mm) if logo else 0
    right_w = 50 * mm
    mid_w = CONTENT_W - left_w - right_w
    name_size = 17
    while name_size > 10 and stringWidth(co["name"], "Helvetica-Bold", name_size) > mid_w - 3 * mm:
        name_size -= 0.5
    company_cell = [
        _p(co["name"], _style("co", fontName="Helvetica-Bold", fontSize=name_size, leading=name_size + 3, textColor=BRAND)),
        _p(co["tagline"], _style("tag", fontName="Helvetica-Oblique", fontSize=9.5, leading=12, textColor=MUTED)),
        Spacer(1, 2 * mm),
        Paragraph(co["address"], _style("addr", fontSize=8.5, leading=11)),
        Paragraph(co["phones"], _style("ph", fontSize=8.5, leading=11)),
        _p(co["email"], _style("em", fontSize=8.5, leading=11, textColor=BRAND)),
    ]
    title_rows = [[_p(kind, _style("title", fontName="Helvetica-Bold", fontSize=22, leading=26, textColor=BRAND, alignment=TA_CENTER))]]
    title_style = [("BOX", (0, 0), (-1, -1), 1.6, BRAND), ("ROUNDEDCORNERS", [5, 5, 5, 5]),
                   ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]
    title_box = Table(title_rows, colWidths=[46 * mm], style=TableStyle(title_style))
    right_cell = [title_box]
    if is_receipt:
        chip_text, chip_color = ("PAID IN FULL", GREEN) if balance <= 0.005 else ("PART PAYMENT", AMBER)
        right_cell += [Spacer(1, 2.5 * mm),
                       _p(chip_text, _style("chip", fontName="Helvetica-Bold", fontSize=10, leading=12, textColor=chip_color, alignment=TA_CENTER))]
    header = Table([[logo or "", company_cell, right_cell]], colWidths=[left_w or 0.1, mid_w, right_w])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story += [header, Spacer(1, 3.5 * mm), HRFlowable(width="100%", thickness=2, color=BRAND, spaceAfter=3 * mm)]

    # ---- reference block
    no_label = "Receipt No." if is_receipt else "Invoice No."
    meta = Table([
        [_p(no_label, st_label), _p(doc.get("number", ""), st_value), _p("Date", st_label), _p(date_text, st_value)],
        [_p("Buyer's Name", st_label), _p(doc.get("buyer", ""), st_value), _p("Destination", st_label), _p(doc.get("destination", ""), st_value)],
        [_p("Buyer's Order No.", st_label), _p(doc.get("order_no", ""), st_value), _p("Consignee", st_label), _p(doc.get("consignee", ""), st_value)],
    ], colWidths=[30 * mm, CONTENT_W / 2 - 30 * mm, 24 * mm, CONTENT_W / 2 - 24 * mm])
    meta.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 3),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE)]))
    story += [meta, Spacer(1, 5 * mm)]

    # ---- items table
    col_w = [14 * mm, 76 * mm, 24 * mm, 28 * mm, 14 * mm, 26 * mm]
    th = _style("th", fontName="Helvetica-Bold", fontSize=9, textColor=colors.white)
    th_r = _style("thr", fontName="Helvetica-Bold", fontSize=9, textColor=colors.white, alignment=TA_RIGHT)
    th_c = _style("thc", fontName="Helvetica-Bold", fontSize=9, textColor=colors.white, alignment=TA_CENTER)
    td = _style("td")
    td_r = _style("tdr", alignment=TA_RIGHT)
    td_c = _style("tdc", alignment=TA_CENTER)
    rows = [[_p("SI No.", th_c), _p("Description of Goods", th), _p("Quantity", th_r), _p("Rate", th_r), _p("Per", th_c), _p("Amount", th_r)]]
    for n, it in enumerate(items, 1):
        per = it.get("per") or "Pcs"
        rows.append([_p(n, td_c), _p(it["description"], td), _p(qty_text(it["qty"], per), td_r),
                     _p(money(it["rate"]), td_r), _p(per, td_c), _p(money(float(it["qty"]) * float(it["rate"])), td_r)])
    for _ in range(max(0, MIN_ROWS - len(items))):
        rows.append([Spacer(1, 12)] + [""] * 5)
    n_body = len(rows) - 1

    tot_style = _style("tot", fontName="Helvetica-Bold", fontSize=10, textColor=colors.white)
    tot_r = _style("totr", fontName="Helvetica-Bold", fontSize=10, textColor=colors.white, alignment=TA_RIGHT)
    rows.append([_p("", tot_style), _p("Total", tot_style), _p(qty_text(total_qty), tot_r), _p(f"UGX {money(total)}", tot_r), "", ""])
    total_row = len(rows) - 1
    extra_styles = []
    if is_receipt:
        lab = _style("lab", fontName="Helvetica-Bold", fontSize=10)
        val = _style("val", fontName="Helvetica-Bold", fontSize=10, alignment=TA_RIGHT, textColor=GREEN)
        rows.append([_p("Amount Paid", lab), "", "", _p(f"UGX {money(paid)}", val), "", ""])
        bal_color = GREEN if balance <= 0.005 else AMBER
        valb = _style("valb", fontName="Helvetica-Bold", fontSize=10, alignment=TA_RIGHT, textColor=bal_color)
        labb = _style("labb", fontName="Helvetica-Bold", fontSize=10, textColor=bal_color)
        rows.append([_p("Balance Due", labb), "", "", _p(f"UGX {money(balance)}", valb), "", ""])
        for r in (total_row + 1, total_row + 2):
            extra_styles += [("SPAN", (0, r), (2, r)), ("SPAN", (3, r), (5, r)), ("LINEBELOW", (0, r), (-1, r), 0.4, LINE)]

    items_tbl = Table(rows, colWidths=col_w, repeatRows=1)
    items_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), INK),
        ("BACKGROUND", (0, total_row), (-1, total_row), INK),
        ("SPAN", (3, total_row), (5, total_row)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, 1), (-1, n_body), 0.4, LINE),
        ("LINEAFTER", (0, 0), (-2, n_body), 0.4, LINE),
        ("BOX", (0, 0), (-1, -1), 0.9, INK),
    ] + extra_styles))
    story += [items_tbl, Spacer(1, 5 * mm)]

    # ---- amount in words + declaration + signature
    words_amount = paid if is_receipt else total
    words_label = "Amount Received (in words)" if is_receipt else "Amount Chargeable (in words)"
    words_block = Table([[[_p(words_label, st_label), _p(amount_in_words(words_amount), _style("words", fontName="Helvetica-Bold", fontSize=10.5, leading=14, textColor=BRAND))]]],
                        colWidths=[CONTENT_W])
    words_block.setStyle(TableStyle([("LINEBEFORE", (0, 0), (0, 0), 3, BRAND), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                                     ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    decl_text = ("We declare that this receipt shows the actual amount received for the goods described and that all particulars are true and correct."
                 if is_receipt else
                 "We declare that this invoice shows the actual price of the goods described and that all particulars are true and correct.")
    declaration = [_p("Declaration", _style("dh", fontName="Helvetica-Bold", fontSize=10.5, leading=14)),
                   _p(decl_text, _style("dt", fontSize=8.5, leading=11.5, textColor=MUTED))]
    signature = Table([[_p(co["signatory"], _style("sg", fontName="Helvetica-Bold", fontSize=9, alignment=TA_CENTER))],
                       [Spacer(1, 15 * mm)],
                       [_p("Authorised Signatory", _style("as", fontSize=8, textColor=MUTED, alignment=TA_CENTER))]],
                      colWidths=[62 * mm])
    signature.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, INK), ("LINEABOVE", (0, 2), (-1, 2), 0.5, LINE),
                                   ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    footer = Table([[declaration, signature]], colWidths=[CONTENT_W - 66 * mm, 66 * mm])
    footer.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, 0), 0),
                                ("RIGHTPADDING", (0, 0), (0, 0), 8 * mm), ("RIGHTPADDING", (1, 0), (1, 0), 0)]))
    story.append(KeepTogether([words_block, Spacer(1, 6 * mm), footer]))

    # ---- page furniture (drawn behind the content)
    def on_page(canvas, _doc):
        canvas.saveState()
        if wm:
            reader, w, h = wm
            canvas.drawImage(reader, (PAGE_W - w) / 2, (PAGE_H - h) / 2 - 8 * mm, width=w, height=h, mask="auto")
        canvas.setFillColor(BRAND)
        canvas.rect(0, PAGE_H - 6 * mm, PAGE_W, 6 * mm, stroke=0, fill=1)
        canvas.rect(0, 0, PAGE_W, 5 * mm, stroke=0, fill=1)
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawCentredString(PAGE_W / 2, 9 * mm, "Thank you for your business.  This is a computer-generated document.")
        canvas.drawRightString(PAGE_W - MARGIN, 9 * mm, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=12 * mm, bottomMargin=16 * mm,
                      title=f"{kind.title()} {doc.get('number', '')}", author=co["name"]).build(
        story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()
