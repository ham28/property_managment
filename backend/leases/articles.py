from ui.format import date_fr, montant


def build_articles(lease):
    inventory = [
        f"- {item.label} : {item.description}"
        for item in lease.property.propertyitem_set.order_by("created_at", "pk").only("label", "description")
    ]
    inventory_text = "\n" + "\n".join(inventory) if inventory else "\nAucun élément répertorié."
    articles = [
        ("Objet", "Le bailleur loue au locataire le bien désigné ci-dessus, à usage d’habitation."),
        ("Durée", f"Du {date_fr(lease.start_date)} au {date_fr(lease.end_date)}."),
        ("Loyer", f"{montant(lease.rent_amount)} par mois, payable au plus tard le {lease.due_day} de chaque mois."),
        ("Caution", f"{montant(lease.deposit_amount)}, versée à la signature, restituée en fin de bail après constat "
         "de l’état du bien, déduction faite des sommes dues et des dégradations."),
        ("Paiement et preuve", "Le locataire déclare chaque paiement dans l’application et le bailleur le confirme. "
         "L’historique horodaté fait foi entre les parties du paiement ou du retard."),
        ("Inventaire d’entrée", "La liste des éléments du bien et leur description fait partie du contrat."
         f"{inventory_text}\nLe locataire rend le bien dans le même état, sauf usure normale."),
        ("Obligations du locataire", "Usage paisible, entretien courant, pas de sous-location sans accord écrit, "
         "paiement de ses consommations (eau, électricité) sauf convention contraire."),
        ("Obligations du bailleur", "Remettre le bien en bon état d’usage, garantir la jouissance paisible, "
         "assurer les grosses réparations."),
        ("Résiliation", "Par l’une des parties, avec un préavis écrit d’un mois."),
        ("Modification", "Aucune modification sans accord signé des deux parties."),
    ]
    if lease.terms_text.strip():
        articles.append(("Clauses particulières", lease.terms_text))
    return articles
