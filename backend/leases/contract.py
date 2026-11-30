from .articles import build_articles
from .snapshot import contract_data


TITLE = "CONTRAT DE BAIL"
def contract_subtitle(lease):
    kind = "meublé" if contract_data(lease)["property"]["furnished"] else "non meublé"
    return f"Logement {kind} à usage d'habitation"


def contract_blocks(lease):
    data = contract_data(lease)
    home = data["property"]
    yield "I. DÉSIGNATION DES PARTIES", "section"
    for key, label in (("landlord", "Bailleur"), ("tenant", "Locataire")):
        party = data[key]
        yield f"{label} : {party['name']} · {party['phone']}", "body"
    yield "désignés ci-après le bailleur et le locataire", "body"
    yield "II. DÉSIGNATION DU LOGEMENT", "section"
    yield f"{home['name']} · {home['kind']} · {home['address']}", "body"
    if home["description"].strip():
        yield home["description"], "body"
    if home["surface_m2"] is not None:
        yield f"Surface : {home['surface_m2']} m²", "body"
    if home["rooms"] is not None:
        yield f"Pièces : {home['rooms']}", "body"
    yield "Il a été convenu ce qui suit :", "body"
    yield "III. CONDITIONS CONVENUES", "section"
    for number, (title, body) in enumerate(build_articles(lease), start=1):
        yield f"{number}) {title}", "article"
        yield body, "body"
    yield "IV. ANNEXES", "section"
    yield "Inventaire d'entrée : article 6 ci-dessus", "body"
    yield "Fait en deux exemplaires numériques, un pour chaque partie, consultables dans l'application.", "body"
