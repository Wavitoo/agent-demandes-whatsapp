"""Relie la file des messages, le graphe et les décisions."""

import logging
import threading

from langgraph.types import Command

from app import agent
from app.base import connexion, conversation

journal = logging.getLogger("agent")
ESSAIS_MAX = 3


def _config(telephone: str) -> dict:
    return {"configurable": {"thread_id": telephone}}


def traiter_un() -> bool:
    """Traite les messages en attente d'une conversation. Renvoie False s'il faut attendre."""
    with connexion() as c:
        x = c.execute(
            "SELECT telephone FROM messages_recus WHERE NOT traite AND essais < %s ORDER BY essais, recu_le LIMIT 1",
            (ESSAIS_MAX,),
        ).fetchone()
    if x is None:
        return False
    tel = x["telephone"]
    with conversation(tel) as c:
        # Compté avant le travail : un message qui fait tomber le programme ne boucle pas sans fin.
        lot = c.execute(
            "UPDATE messages_recus SET essais = essais + 1 WHERE telephone = %s AND NOT traite RETURNING wamid, texte, recu_le",
            (tel,),
        ).fetchall()
        if not lot:
            return True
        lot.sort(key=lambda m: m["recu_le"])
        graphe = agent.construire(c)
        entree = {"telephone": tel, "dernier": lot[-1]["wamid"], "tours": 0, "devis": None,
                  "messages": [{"role": "user", "content": m["texte"]} for m in lot]}  # fmt: skip
        deja = graphe.get_state(_config(tel)).values.get("dernier") == entree["dernier"]
        try:
            # Même dernier message : un essai précédent a échoué en route, on reprend où il s'est arrêté.
            graphe.invoke(None if deja else entree, _config(tel))
        except Exception:
            journal.exception("échec du traitement")  # le message reste dans la file
            return False
        c.execute("UPDATE messages_recus SET traite = true WHERE wamid = ANY(%s)", ([m["wamid"] for m in lot],))
    return True


class Refus(Exception):
    pass


def decider(identifiant: str, action: str, texte: str = "") -> None:
    """Applique une décision humaine : envoyer, refuser ou reessayer."""
    with connexion() as c:
        x = c.execute("SELECT telephone FROM propositions WHERE id = %s", (identifiant,)).fetchone()
    if x is None:
        raise Refus("proposition inconnue")
    with conversation(x["telephone"]) as c:
        ancien = "erreur" if action == "reessayer" else "en_attente"
        nouveau = "refusee" if action == "refuser" else "en_cours"
        if (
            action != "refuser"
            and not c.execute(
                "SELECT 1 FROM messages_recus WHERE telephone = %s AND recu_le > now() - interval '24 hours'",
                (x["telephone"],),
            ).fetchone()
        ):
            raise Refus("plus de 24 h depuis le dernier message du client : WhatsApp demande un modèle approuvé")
        pris = c.execute(
            "UPDATE propositions SET statut = %s, reponse = CASE WHEN %s = '' THEN reponse ELSE %s END"
            " WHERE id = %s AND statut = %s RETURNING reponse",
            (nouveau, texte, texte, identifiant, ancien),
        ).fetchone()
        if pris is None:
            raise Refus("proposition déjà traitée ou remplacée par une plus récente")
        graphe, config = agent.construire(c), _config(x["telephone"])
        etape = graphe.get_state(config).next
        try:
            if etape == ("valider",):
                graphe.invoke(Command(resume={"envoyer": action != "refuser", "texte": pris["reponse"]}), config)
            elif etape:
                graphe.invoke(None, config)  # reprend à l'étape qui a échoué, sans refaire les précédentes
            if graphe.get_state(config).next:
                raise RuntimeError("le graphe ne s'est pas terminé")
        except Exception as e:
            journal.exception("échec de l'envoi")
            c.execute("UPDATE propositions SET statut = 'erreur' WHERE id = %s", (identifiant,))
            raise Refus("le CRM ou WhatsApp ne répond pas, vous pouvez réessayer") from e
        if action != "refuser":
            c.execute("UPDATE propositions SET statut = 'envoyee' WHERE id = %s", (identifiant,))


def reprendre_apres_arret() -> None:
    """Un envoi interrompu par un arrêt du programme est rendu à l'équipe, qui décide de recommencer."""
    with connexion() as c:
        c.execute("UPDATE propositions SET statut = 'erreur' WHERE statut = 'en_cours'")


def boucle(arret: threading.Event, reveil: threading.Event) -> None:
    while not arret.is_set():
        try:
            if traiter_un():
                continue
        except Exception:
            journal.exception("base indisponible")
        reveil.wait(5)
        reveil.clear()
