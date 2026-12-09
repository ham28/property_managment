from io import BytesIO
from xml.sax.saxutils import escape

from django.utils.timezone import localtime
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from leases.lifecycle import lease_period
from ui.format import date_fr, datetime_fr, mois_annee, montant

from .models import Payment


STATES = {
    Payment.Status.CONFIRMED: "Payé",
    Payment.Status.DECLARED: "En attente",
    Payment.Status.REJECTED: "Refusé",
}


def latest_payment(due):
    payments = list(due.payments.all())
    for status in (Payment.Status.CONFIRMED, Payment.Status.DECLARED, Payment.Status.REJECTED):
        payment = next((item for item in payments if item.status == status), None)
        if payment:
            return payment
    return None


def history_rows(lease, today):
    rows = []
    for due in lease.rentdue_set.prefetch_related("payments").order_by("due_date", "pk"):
        payment = latest_payment(due)
        if payment:
            state = STATES[payment.status]
        else:
            state = "En retard" if due.due_date < today else "À venir"
        rows.append((due, payment, state))
    return rows


def payment_history_pdf(lease, today, generated_at):
    output = BytesIO()
    document = SimpleDocTemplate(
        output, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=36, bottomMargin=50,
        title="Historique des paiements", author="Gestion locative",
    )
    defaults = getSampleStyleSheet()
    ink = colors.HexColor("#173247")
    styles = {
        "title": ParagraphStyle("title", parent=defaults["Title"], alignment=TA_CENTER, spaceAfter=2, textColor=ink),
        "subtitle": ParagraphStyle("subtitle", alignment=TA_CENTER, fontSize=10, leading=12, spaceAfter=10),
        "body": ParagraphStyle("body", parent=defaults["BodyText"], fontSize=9.5, leading=12, spaceBefore=1),
        "cell": ParagraphStyle("cell", parent=defaults["BodyText"], fontSize=9, leading=11),
        "head": ParagraphStyle("head", parent=defaults["BodyText"], fontSize=9, leading=11, fontName="Helvetica-Bold"),
        "timestamp": ParagraphStyle("timestamp", fontName="Times-Roman", fontSize=7, leading=9, spaceBefore=6,
                                    textColor=colors.HexColor("#666666")),
    }

    def paragraph(value, style="body"):
        return Paragraph(escape(str(value)), styles[style])

    rows = history_rows(lease, today)
    story = [
        paragraph("Historique des paiements", "title"),
        paragraph(f"{lease.property.name} · {lease.tenant.account.full_name}", "subtitle"),
        paragraph(f"Période : {lease_period(lease)}"),
        Spacer(1, 8),
    ]
    data = [[paragraph("Mois d'échéance", "head"), paragraph("Montant", "head"), paragraph("État", "head"),
             paragraph("Date de décision", "head"), paragraph("Référence", "head")]]
    for due, payment, state in rows:
        decided = date_fr(localtime(payment.decided_at)) if payment and payment.decided_at else "—"
        reference = payment.reference if payment and payment.reference else "—"
        data.append([
            paragraph(mois_annee(due.period), "cell"),
            paragraph(montant(payment.amount if payment else due.amount), "cell"),
            paragraph(state, "cell"),
            paragraph(decided, "cell"),
            paragraph(reference, "cell"),
        ])
    table = Table(data, colWidths=[92, 96, 78, 104, 92], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EDF2F6")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CCD6DD")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(table)

    totals = {label: 0 for label in STATES.values()}
    for _, payment, state in rows:
        if payment and state in totals:
            totals[state] += payment.amount
    totals_table = Table([[paragraph("Payé", "head"), paragraph(montant(totals["Payé"]), "cell"),
                           paragraph("En attente", "head"), paragraph(montant(totals["En attente"]), "cell"),
                           paragraph("Refusé", "head"), paragraph(montant(totals["Refusé"]), "cell")]],
                         colWidths=[58, 108, 78, 108, 58, 108])
    totals_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    story.append(totals_table)
    story.append(paragraph(f"Document généré le {datetime_fr(generated_at)}", "timestamp"))
    document.build(story)
    return output.getvalue()
