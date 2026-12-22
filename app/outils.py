"""Outils donnés au modèle. Tous en lecture : il ne peut ni écrire dans le CRM ni envoyer un message."""

from datetime import date

import httpx

from app import externes
from app.base import connexion

ARTICLES = {
    "type": "array",
    "minItems": 1,
    "items": {
        "type": "object",
        "required": ["reference", "quantite"],
        "properties": {"reference": {"type": "string"}, "quantite": {"type": "integer", "minimum": 1}},
    },
}


def _outil(nom: str, description: str, proprietes: dict) -> dict:
    parametres = {"type": "object", "properties": proprietes, "required": list(proprietes)}
    return {"type": "function", "function": {"name": nom, "description": description, "parameters": parametres}}


DEFINITIONS = [
    _outil("consulter_catalogue", "Liste les articles à louer : référence, nom, prix par jour.", {}),
    _outil("fiche_client", "Fiche CRM du client qui écrit. Vide s'il est inconnu.", {}),
    _outil(
        "calculer_devis",
        "Vérifie le stock et calcule le prix. À appeler avant d'annoncer un prix ou une disponibilité.",
        {
            "articles": ARTICLES,
            "debut": {"type": "string", "description": "premier jour, AAAA-MM-JJ"},
            "fin": {"type": "string", "description": "dernier jour inclus, AAAA-MM-JJ"},
        },
    ),
    _outil(
        "proposer_reponse",
        "Termine le travail : propose une réponse, qu'une personne relira avant l'envoi.",
        {
            "type": {
                "type": "string",
                "enum": ["devis", "question", "humain"],
                "description": "devis : prix annoncé. question : il manque une information au client. humain : réclamation, urgence ou sujet hors location.",
            },
            "reponse": {"type": "string", "description": "message complet pour le client, en français"},
            "resume": {
                "type": "string",
                "description": "une phrase pour l'équipe : ce que demande le client. Rien n'est encore envoyé.",
            },
        },
    ),
]


def catalogue() -> list[dict]:
    with connexion() as c:
        lignes = c.execute("SELECT reference, nom, prix_jour FROM articles ORDER BY reference").fetchall()
    return [{**x, "prix_jour": float(x["prix_jour"])} for x in lignes]


def calculer_devis(articles: list[dict], debut: str, fin: str) -> dict:
    d, f = date.fromisoformat(debut), date.fromisoformat(fin)
    if d < date.today():
        return {"erreur": "la date de début est passée"}
    if not 0 <= (f - d).days < 60:
        return {"erreur": "dates incohérentes ou location de plus de 60 jours"}
    jours = (f - d).days + 1
    quantites: dict[str, int] = {}
    for a in articles:
        n = int(a["quantite"])
        if n < 1:
            return {"erreur": "quantité invalide"}
        quantites[a["reference"]] = quantites.get(a["reference"], 0) + n
    lignes, manques = [], []
    with connexion() as c:
        for reference, n in quantites.items():
            x = c.execute(
                "SELECT a.nom, a.prix_jour, a.stock - coalesce((SELECT sum(r.quantite) FROM reservations r"
                " WHERE r.reference = a.reference AND r.debut <= %s AND r.fin >= %s), 0) AS libres"
                " FROM articles a WHERE a.reference = %s",
                (f, d, reference),
            ).fetchone()
            if x is None:
                return {"erreur": f"référence inconnue : {reference}. Consulte le catalogue."}
            if x["libres"] < n:
                manques.append(
                    {"reference": reference, "nom": x["nom"], "demande": n, "libres": max(0, int(x["libres"]))}
                )
            montant = float(x["prix_jour"] * n * jours)
            lignes.append({"reference": reference, "nom": x["nom"], "quantite": n, "montant": montant})
    devis = {"debut": debut, "fin": fin, "jours": jours, "disponible": not manques, "manques": manques}
    return {**devis, "lignes": lignes, "total": round(sum(x["montant"] for x in lignes), 2)}


def executer(nom: str, arguments: dict, telephone: str) -> dict | list:
    """Une erreur de l'outil est rendue au modèle, qui peut se corriger."""
    try:
        if nom == "consulter_catalogue":
            return catalogue()
        if nom == "fiche_client":
            # Le numéro vient de la conversation, jamais du modèle : il ne peut pas lire une autre fiche.
            return externes.crm_contact(telephone) or {}
        if nom == "calculer_devis":
            return calculer_devis(arguments["articles"], arguments["debut"], arguments["fin"])
        return {"erreur": f"outil inconnu : {nom}"}
    except httpx.HTTPError:
        return {"erreur": "service indisponible"}
    except (KeyError, TypeError, ValueError) as e:
        return {"erreur": f"arguments invalides : {e}"}
