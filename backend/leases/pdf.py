from io import BytesIO
from xml.sax.saxutils import escape

from PIL import Image as PillowImage, ImageOps
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ui.format import datetime_fr

from .articles import build_articles
from .models import LeaseSignature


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


def lease_pdf(lease, signatures, generated_at):
    output = BytesIO()
    document = SimpleDocTemplate(
        output, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=44, bottomMargin=50,
        title="Contrat de bail", author="Gestion locative",
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle("BailTitre", parent=styles["Title"], alignment=TA_CENTER, spaceAfter=12,
                              textColor=colors.HexColor("#173247")))
    styles["Heading2"].textColor = colors.HexColor("#173247")
    styles["BodyText"].spaceBefore = 2

    def paragraph(value, style="BodyText"):
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), styles[style])

    def footer(canvas, doc):
        canvas.setStrokeColor(colors.HexColor("#CCD6DD"))
        canvas.line(48, 42, A4[0] - 48, 42)
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor("#394B59"))
        canvas.drawString(48, 28, f"Contrat de bail · Version {lease.version} · Page {doc.page}")

    tenant = lease.tenant.account
    story = [
        paragraph("Contrat de bail", "BailTitre"),
        paragraph(f"Document généré le {datetime_fr(generated_at)}"),
        paragraph("Parties", "Heading2"),
        paragraph(f"Bailleur : {lease.landlord.full_name} · {lease.landlord.phone}"),
        paragraph(f"Locataire : {tenant.full_name} · {tenant.phone}"),
        paragraph("Bien", "Heading2"),
        paragraph(f"{lease.property.name} · {lease.property.get_kind_display()} · {lease.property.address}"),
    ]
    styles.add(ParagraphStyle("Article", parent=styles["Heading2"], fontSize=11, leading=13,
                              spaceBefore=5, spaceAfter=2))
    for number, (title, body) in enumerate(build_articles(lease), start=1):
        story.extend([paragraph(f"{number}) {title}", "Article"), paragraph(body)])

    by_role = {signature.role: signature for signature in signatures}
    columns = []
    for role in (LeaseSignature.Role.LANDLORD, LeaseSignature.Role.TENANT):
        signature = by_role[role]
        columns.append([
            paragraph(role.label, "Article"),
            paragraph(signature.signer.full_name),
            paragraph(f"Signé le {datetime_fr(signature.signed_at)}"),
            Spacer(1, 5),
            thumbnail(signature.image, 180, 58),
        ])
    table = Table([columns], colWidths=[(document.width - 12) / 2] * 2)
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CCD6DD")),
        ("LINEBEFORE", (1, 0), (1, 0), 0.5, colors.HexColor("#CCD6DD")),
    ]))
    story.append(KeepTogether([paragraph("Signatures", "Heading2"), table]))
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
