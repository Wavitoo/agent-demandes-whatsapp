"""Appels aux services externes : WhatsApp (API Cloud de Meta) et CRM."""

import hashlib
import hmac
import os

import httpx

DELAI = 15


def signature_valide(corps: bytes, entete: str) -> bool:
    attendue = "sha256=" + hmac.new(os.environ["WHATSAPP_SECRET"].encode(), corps, hashlib.sha256).hexdigest()
    return hmac.compare_digest(attendue.encode(), entete.encode())


def messages_texte(charge: dict) -> list[dict]:
    """Extrait les messages d'une notification. Les accusés de lecture et d'envoi sont ignorés."""
    trouves = []
    for entree in charge.get("entry", []):
        for changement in entree.get("changes", []):
            for m in changement.get("value", {}).get("messages", []):
                texte = m["text"]["body"] if m.get("type") == "text" else f"[{m.get('type')} non lu par l'assistant]"
                trouves.append({"wamid": m["id"], "telephone": m["from"], "texte": texte[:4000]})
    return trouves


def envoyer_whatsapp(telephone: str, texte: str) -> str:
    r = httpx.post(
        f"{os.environ['WHATSAPP_URL']}/{os.environ['WHATSAPP_NUMERO_ID']}/messages",
        headers={"Authorization": f"Bearer {os.environ['WHATSAPP_JETON']}"},
        json={"messaging_product": "whatsapp", "to": telephone, "type": "text", "text": {"body": texte}},
        timeout=DELAI,
    )
    r.raise_for_status()
    return r.json()["messages"][0]["id"]


def _crm(methode: str, chemin: str, **options) -> httpx.Response:
    entetes = {"Authorization": f"Bearer {os.environ['CRM_JETON']}", **options.pop("headers", {})}
    return httpx.request(methode, os.environ["CRM_URL"] + chemin, headers=entetes, timeout=DELAI, **options)


def crm_contact(telephone: str) -> dict | None:
    r = _crm("GET", f"/contacts/{telephone}")
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


def crm_enregistrer(telephone: str, affaire: dict, cle: str) -> str:
    """Crée le contact s'il manque, puis l'affaire. La clé évite un doublon si on recommence."""
    _crm("PUT", f"/contacts/{telephone}", json={"source": "whatsapp"}).raise_for_status()
    r = _crm("POST", "/affaires", json={"telephone": telephone, **affaire}, headers={"Idempotency-Key": cle})
    r.raise_for_status()
    return r.json()["id"]
