"""Vraie base PostgreSQL, faux WhatsApp et faux CRM servis en HTTP, modèle remplaçant à règles."""

import os
import threading
import time

os.environ.pop("LLM_URL", None)
os.environ.setdefault("DATABASE_URL", "postgresql://agent:test@127.0.0.1:5444/agent")
os.environ.update(
    WHATSAPP_URL="http://127.0.0.1:8029/whatsapp",
    WHATSAPP_NUMERO_ID="42",
    WHATSAPP_JETON="jeton-wa",
    WHATSAPP_SECRET="secret-wa",
    WHATSAPP_VERIFICATION="verif",
    CRM_URL="http://127.0.0.1:8029/crm",
    CRM_JETON="jeton-crm",
    MOT_DE_PASSE_EQUIPE="equipe",
)

import pytest  # noqa: E402
import uvicorn  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import traitement  # noqa: E402
from app.api import app  # noqa: E402
from app.base import connexion  # noqa: E402
from simulateur import app as simulateur  # noqa: E402


@pytest.fixture(scope="session")
def client():
    serveur = uvicorn.Server(uvicorn.Config(simulateur.app, port=8029, log_level="error"))
    threading.Thread(target=serveur.run, daemon=True).start()
    while not serveur.started:
        time.sleep(0.05)
    # La file est traitée à la demande dans les tests, pas en arrière-plan.
    boucle, traitement.boucle = traitement.boucle, lambda *_: None
    with TestClient(app, follow_redirects=False) as c:
        c.auth = ("equipe", "equipe")
        yield c
    traitement.boucle = boucle
    serveur.should_exit = True


@pytest.fixture(autouse=True)
def propre(client):
    with connexion() as c:
        c.execute("TRUNCATE messages_recus, propositions, checkpoints, checkpoint_blobs, checkpoint_writes")
    simulateur.envoyes.clear()
    simulateur.affaires.clear()
    simulateur.pannes.clear()
