"""Graphe LangGraph : réfléchir, consulter, proposer, attendre une personne, puis agir."""

import json
import re
import uuid
from operator import add
from typing import Annotated, Literal, TypedDict

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg.types.json import Jsonb

from app import externes, modeles, outils
from app.base import connexion

TOURS_MAX = 6
HISTORIQUE = 40


class Etat(TypedDict, total=False):
    telephone: str
    dernier: str  # identifiant du dernier message reçu
    messages: Annotated[list[dict], add]
    tours: int
    devis: dict | None
    proposition: dict
    texte_final: str


def recents(messages: list[dict]) -> list[dict]:
    """Garde la fin de l'historique, en commençant par un message du client."""
    fin = messages[-HISTORIQUE:]
    debut = next((i for i, m in enumerate(fin) if m["role"] == "user"), 0)
    return fin[debut:]


def reflechir(etat: Etat) -> dict:
    messages = recents(etat["messages"])
    m = modeles.completer(messages, outils.DEFINITIONS)
    if not m["tool_calls"]:
        # Certains modèles ignorent l'obligation d'utiliser un outil : un seul rappel, non gardé dans l'historique.
        rappel = {
            "role": "user",
            "content": "Rappel automatique : appelle un outil. Pour répondre au client, utilise proposer_reponse.",
        }
        m = modeles.completer([*messages, m, rappel], outils.DEFINITIONS)
    return {"messages": [m], "tours": etat["tours"] + 1}


def _appels(etat: Etat) -> list[dict]:
    return etat["messages"][-1].get("tool_calls") or []


def suite(etat: Etat) -> Literal["consulter", "proposer"]:
    noms = [a["function"]["name"] for a in _appels(etat)]
    return "proposer" if not noms or "proposer_reponse" in noms or etat["tours"] >= TOURS_MAX else "consulter"


def _arguments(appel: dict) -> dict:
    try:
        a = json.loads(appel["function"]["arguments"])
        return a if isinstance(a, dict) else {}
    except (TypeError, ValueError):
        return {}


def consulter(etat: Etat) -> dict:
    reponses, devis = [], etat.get("devis")
    for appel in _appels(etat):
        nom = appel["function"]["name"]
        resultat = outils.executer(nom, _arguments(appel), etat["telephone"])
        if nom == "calculer_devis":
            devis = None if "erreur" in resultat else resultat
        contenu = json.dumps(resultat, ensure_ascii=False)
        reponses.append({"role": "tool", "tool_call_id": appel["id"], "content": contenu})
    return {"messages": reponses, "devis": devis}


def montants(texte: str) -> set[float]:
    bruts = re.findall(r"(\d[\d \u00a0\u202f]*(?:[.,]\d{1,2})?) ?(?:€|euros?)", texte)
    return {float(re.sub(r"\s", "", b).replace(",", ".")) for b in bruts}


def alertes(type_: str, reponse: str, devis: dict | None) -> list[str]:
    """Contrôles faits par le code, affichés à la personne qui valide."""
    trouvees = []
    permis = {x["prix_jour"] for x in outils.catalogue()}
    if devis:
        permis |= {devis["total"], *(x["montant"] for x in devis["lignes"])}
    if inconnus := montants(reponse) - permis:
        trouvees.append("montant absent du devis calculé : " + ", ".join(f"{m:g} €" for m in sorted(inconnus)))
    if type_ == "devis" and not devis:
        trouvees.append("devis annoncé sans calcul")
    if devis and not devis["disponible"]:
        trouvees.append(
            "stock insuffisant : " + ", ".join(f"{m['nom']} (reste {m['libres']})" for m in devis["manques"])
        )
    return trouvees


def preparer(etat: Etat) -> dict:
    """Transforme la dernière réponse du modèle en proposition contrôlée."""
    appel = next((a for a in _appels(etat) if a["function"]["name"] == "proposer_reponse"), None)
    a = _arguments(appel) if appel else {}
    devis = etat.get("devis")
    if a.get("type") in ("devis", "question", "humain") and str(a.get("reponse") or "").strip():
        p = {"type": a["type"], "reponse": a["reponse"].strip(), "resume": str(a.get("resume") or "")}
        p["alertes"] = alertes(p["type"], p["reponse"], devis)
    elif not _appels(etat) and etat["messages"][-1]["content"].strip():
        # Le modèle a écrit directement au client au lieu d'utiliser l'outil : on garde son texte, signalé.
        texte = etat["messages"][-1]["content"].strip()
        p = {"type": "humain", "reponse": texte, "resume": "Réponse hors format"}
        p["alertes"] = ["réponse hors format, à relire de près", *alertes(p["type"], texte, devis)]
    else:
        p = {"type": "humain", "reponse": "Bonjour, votre message est bien reçu, un collègue vous répond rapidement.",
             "resume": "L'assistant n'a pas abouti", "alertes": ["réponse à écrire à la main"]}  # fmt: skip
    p["reponse"] = p["reponse"].replace("**", "*")  # WhatsApp met en gras avec une seule étoile
    return p


def proposer(etat: Etat) -> dict:
    p, devis = preparer(etat), etat.get("devis")
    # Identifiant stable : rejouer cette étape après une panne ne crée pas de deuxième proposition.
    p["id"] = str(uuid.uuid5(uuid.NAMESPACE_URL, etat["dernier"]))
    with connexion() as c, c.transaction():
        c.execute("UPDATE propositions SET statut = 'remplacee' WHERE telephone = %s AND statut IN ('en_attente', 'erreur') AND id <> %s",
                  (etat["telephone"], p["id"]))  # fmt: skip
        c.execute(
            "INSERT INTO propositions (id, telephone, type, resume, reponse, devis, alertes) VALUES (%s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT DO NOTHING",
            (p["id"], etat["telephone"], p["type"], p["resume"], p["reponse"], Jsonb(devis), Jsonb(p["alertes"])),
        )
    # Chaque appel d'outil doit avoir sa réponse dans l'historique.
    suivi = [
        {"role": "tool", "tool_call_id": x["id"], "content": '"transmis à une personne pour relecture"'}
        for x in _appels(etat)
    ]
    return {"proposition": p, "messages": suivi}


def valider(etat: Etat) -> Command[Literal["enregistrer", "__end__"]]:
    """Le graphe s'arrête ici, état enregistré en base, jusqu'à la décision d'une personne."""
    decision = interrupt({"proposition": etat["proposition"]["id"]})
    if not decision["envoyer"]:
        note = {"role": "assistant", "content": "(réponse refusée par l'équipe, rien n'a été envoyé)"}
        return Command(goto=END, update={"messages": [note]})
    return Command(goto="enregistrer", update={"texte_final": decision["texte"]})


def enregistrer(etat: Etat) -> dict:
    p = etat["proposition"]
    affaire = {
        "type": p["type"],
        "resume": p["resume"],
        "montant": (etat.get("devis") or {}).get("total") if p["type"] == "devis" else None,
    }
    externes.crm_enregistrer(etat["telephone"], affaire, p["id"])
    return {}


def envoyer(etat: Etat) -> dict:
    externes.envoyer_whatsapp(etat["telephone"], etat["texte_final"])
    return {"messages": [{"role": "assistant", "content": etat["texte_final"]}]}


def construire(connexion_etat):
    g = StateGraph(Etat)
    for noeud in (reflechir, consulter, proposer, valider, enregistrer, envoyer):
        g.add_node(noeud.__name__, noeud)
    g.add_edge(START, "reflechir")
    g.add_conditional_edges("reflechir", suite)
    g.add_edge("consulter", "reflechir")
    g.add_edge("proposer", "valider")
    g.add_edge("enregistrer", "envoyer")
    g.add_edge("envoyer", END)
    return g.compile(checkpointer=PostgresSaver(connexion_etat))
