from datetime import date

from ui.format import date_fr, montant

from .snapshot import clause_lines, contract_data


def build_articles(lease):
    data = contract_data(lease)
    inventory = [
        f"- {item['label']} : {item['description']}" for item in data["inventory"]
    ]
    inventory_text = "\n" + "\n".join(inventory) if inventory else "\nAucun élément répertorié."
    furnished = data["property"]["furnished"]
    furniture_terms = ("\nLe logement est loué meublé : les meubles et équipements listés ci-dessus "
                       "sont remis au locataire.") if furnished else ""
    start, end = (date_fr(date.fromisoformat(data[key])) for key in ("start_date", "end_date"))
    articles = [
        ("Objet", "Le bailleur loue au locataire le bien désigné ci-dessus, à usage d’habitation."),
        ("Durée", f"Du {start} au {end}."),
        ("Loyer", f"{montant(data['rent_amount'])} par mois, payable au plus tard le {data['due_day']} de chaque mois."),
        ("Caution", f"{montant(data['deposit_amount'])}, versée à la signature, restituée en fin de bail après constat "
         "de l’état du bien, déduction faite des sommes dues et des dégradations."),
        ("Paiement et preuve", "Le locataire déclare chaque paiement dans l’application et le bailleur le confirme. "
         "L’historique horodaté fait foi entre les parties du paiement ou du retard."),
        ("Inventaire d'entrée et état du mobilier" if furnished else "Inventaire d’entrée",
         "La liste des éléments du bien et leur description fait partie du contrat."
         f"{inventory_text}{furniture_terms}\nLe locataire rend le bien dans le même état, sauf usure normale."),
        ("Obligations du locataire", "Usage paisible, entretien courant, pas de sous-location sans accord écrit, "
         "paiement de ses consommations (eau, électricité) sauf convention contraire."),
        ("Obligations du bailleur", "Remettre le bien en bon état d’usage, garantir la jouissance paisible, "
         "assurer les grosses réparations."),
        ("Résiliation", "Par l’une des parties, avec un préavis écrit d’un mois."),
        ("Modification", "Aucune modification sans accord signé des deux parties."),
    ]
    clauses = data.get("clauses", clause_lines(data["terms_text"]))
    if clauses:
        articles.append(("Clauses particulières", "\n".join(f"{i} - {clause}" for i, clause in enumerate(clauses, 1))))
    return articles
