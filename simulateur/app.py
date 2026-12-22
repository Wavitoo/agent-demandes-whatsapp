"""Faux WhatsApp et faux CRM, pour essayer le projet sans compte. Tout est gardé en mémoire."""

import os

from fastapi import FastAPI, Header, HTTPException

app = FastAPI()
envoyes: list[dict] = []
contacts: dict[str, dict] = {"33199000001": {"nom": "Association des Trois Moulins", "locations": 4}}
affaires: dict[str, dict] = {}
pannes: set[str] = set()


def verifier(authorization: str, attendu: str) -> None:
    if authorization != f"Bearer {os.environ[attendu]}":
        raise HTTPException(401)


@app.post("/whatsapp/{numero_id}/messages")
def envoyer(numero_id: str, corps: dict, authorization: str = Header("")):
    verifier(authorization, "WHATSAPP_JETON")
    if "whatsapp" in pannes:
        raise HTTPException(503)
    envoyes.append({"a": corps["to"], "texte": corps["text"]["body"]})
    return {"messages": [{"id": f"wamid.sortant{len(envoyes)}"}]}


@app.get("/crm/contacts/{telephone}")
def contact(telephone: str, authorization: str = Header("")):
    verifier(authorization, "CRM_JETON")
    if telephone not in contacts:
        raise HTTPException(404)
    return contacts[telephone]


@app.put("/crm/contacts/{telephone}")
def creer_contact(telephone: str, corps: dict, authorization: str = Header("")):
    verifier(authorization, "CRM_JETON")
    return contacts.setdefault(telephone, corps)


@app.post("/crm/affaires", status_code=201)
def creer_affaire(corps: dict, idempotency_key: str = Header(), authorization: str = Header("")):
    verifier(authorization, "CRM_JETON")
    if "crm" in pannes:
        raise HTTPException(503)
    return affaires.setdefault(idempotency_key, {"id": f"affaire-{len(affaires) + 1}", **corps})


@app.get("/journal")
def journal():
    return {"envoyes": envoyes, "contacts": contacts, "affaires": list(affaires.values())}


@app.put("/pannes")
def regler_pannes(services: list[str]):
    pannes.clear()
    pannes.update(services)
