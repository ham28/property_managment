from io import BytesIO
from xml.sax.saxutils import escape

from PIL import Image as PillowImage, ImageOps
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ui.format import datetime_fr

from .contract import TITLE, contract_blocks, contract_subtitle
from .models import LeaseSignature
from .snapshot import contract_data


def thumbnail(source, max_width, max_height):
    with source.open("rb") as file, PillowImage.open(file) as image:
        scaled = ImageOps.exif_transpose(image).convert("RGBA")
        scaled.thumbnail((int(max_width * 3), int(max_height * 3)))
        flattened = PillowImage.new("RGB", scaled.size, "white")
        flattened.paste(scaled, mask=scaled.getchannel("A"))
        output = BytesIO()
        flattened.save(output, format="PNG")
    width, height = flattened.size
    scale = min(max_width / width, max_height / height, 1)
    output.seek(0)
    return Image(output, width=width * scale, height=height * scale, hAlign="LEFT")


def lease_pdf(lease, signatures, generated_at, *, preview=False):
    output = BytesIO()
    document = SimpleDocTemplate(
        output, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=36, bottomMargin=50,
        title="Contrat de bail", author="Gestion locative",
    )
    defaults = getSampleStyleSheet()
    ink = colors.HexColor("#173247")
    section = ParagraphStyle("section", parent=defaults["Heading2"], fontSize=11, leading=13,
                             spaceBefore=7, spaceAfter=3, textColor=ink)
    styles = {
        "title": ParagraphStyle("title", parent=defaults["Title"], alignment=TA_CENTER, spaceAfter=2, textColor=ink),
        "subtitle": ParagraphStyle("subtitle", alignment=TA_CENTER, fontSize=10, leading=12, spaceAfter=9),
        "section": section,
        "article": ParagraphStyle("article", parent=section, fontSize=10, leading=11, spaceBefore=4, spaceAfter=1),
        "body": ParagraphStyle("body", parent=defaults["BodyText"], fontSize=9.5, leading=11, spaceBefore=1),
        "timestamp": ParagraphStyle("timestamp", fontName="Times-Roman", fontSize=7, leading=9, spaceBefore=5,
                                    textColor=colors.HexColor("#666666")),
    }

    def paragraph(value, style="body"):
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), styles[style])

    def footer(canvas, doc):
        canvas.setStrokeColor(colors.HexColor("#CCD6DD"))
        canvas.line(48, 42, A4[0] - 48, 42)
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor("#394B59"))
        canvas.drawString(48, 28, f"Contrat de bail · Version {lease.version} · Page {doc.page}")

    story = [paragraph(TITLE, "title"), paragraph(contract_subtitle(lease), "subtitle")]
    if preview:
        story.insert(0, paragraph("APERÇU — NON SIGNÉ", "timestamp"))
    story.extend(paragraph(value, style) for value, style in contract_blocks(lease))

    by_role = {signature.role: signature for signature in signatures}
    columns = []
    data = contract_data(lease)
    for role in (LeaseSignature.Role.LANDLORD, LeaseSignature.Role.TENANT):
        column = [
            paragraph(role.label, "article"),
            paragraph(data[role]["name"]),
        ]
        if preview:
            column.extend([paragraph("À signer"), Spacer(1, 51)])
        else:
            column.extend([paragraph("Lu et approuvé"), Spacer(1, 5), thumbnail(by_role[role].image, 148, 46)])
        columns.append(column)
    table = Table([columns], colWidths=[(document.width - 12) / 2] * 2)
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(KeepTogether([paragraph("Signatures", "section"), table,
                               paragraph(f"Document généré le {datetime_fr(generated_at)}", "timestamp")]))
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
