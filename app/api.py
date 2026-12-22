import hmac
import html
import json
import os
import threading
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from langgraph.checkpoint.postgres import PostgresSaver

from app import externes, traitement
from app.base import connexion, creer_schema

arret, reveil = threading.Event(), threading.Event()


@asynccontextmanager
async def cycle(_: FastAPI):
    creer_schema()
    with connexion() as c:
        PostgresSaver(c).setup()
    traitement.reprendre_apres_arret()
    arret.clear()
    fil = threading.Thread(target=traitement.boucle, args=(arret, reveil), daemon=True)
    fil.start()
    yield
    arret.set()
    reveil.set()
    fil.join(10)


app = FastAPI(title="Agent de demandes WhatsApp", lifespan=cycle, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/sante")
def sante():
    with connexion() as c:
        return c.execute("SELECT count(*) AS en_file FROM messages_recus WHERE NOT traite").fetchone()


@app.get("/whatsapp", response_class=PlainTextResponse)
def verifier_abonnement(request: Request):
    """Meta appelle cette adresse une fois, à la création du webhook."""
    q = request.query_params
    if hmac.compare_digest(q.get("hub.verify_token", "").encode(), os.environ["WHATSAPP_VERIFICATION"].encode()):
        return q.get("hub.challenge", "")
    raise HTTPException(403)


@app.post("/whatsapp")
async def recevoir(request: Request):
    """Enregistre et répond tout de suite. Le travail se fait ensuite, dans la file."""
    corps = await request.body()
    if not externes.signature_valide(corps, request.headers.get("x-hub-signature-256", "")):
        raise HTTPException(403)
    messages = externes.messages_texte(json.loads(corps))
    await run_in_threadpool(ranger, messages)
    reveil.set()
    return {"recus": len(messages)}


def ranger(messages: list[dict]) -> None:
    with connexion() as c:
        for m in messages:
            c.execute(
                "INSERT INTO messages_recus (wamid, telephone, texte) VALUES (%(wamid)s, %(telephone)s, %(texte)s) ON CONFLICT DO NOTHING",
                m,
            )


def equipe(identifiants: Annotated[HTTPBasicCredentials, Depends(HTTPBasic())]) -> None:
    if not hmac.compare_digest(identifiants.password.encode(), os.environ["MOT_DE_PASSE_EQUIPE"].encode()):
        raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})


def meme_site(request: Request) -> None:
    """Le navigateur renvoie le mot de passe tout seul : on refuse les formulaires postés depuis un autre site."""
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        raise HTTPException(403)


STYLE = """body{font:16px system-ui;max-width:44rem;margin:2rem auto;padding:0 1rem;color:#1c2430}
article{border:1px solid #cbd5e1;border-radius:8px;padding:1rem;margin:1rem 0}h2{font-size:1.05rem;margin:0 0 .6rem}
.client{background:#f1f5f9;border-radius:6px;padding:.6rem;white-space:pre-wrap}.alerte{background:#fef3c7;border-radius:6px;padding:.6rem}
textarea{field-sizing:content;width:100%;box-sizing:border-box;font:inherit;padding:.6rem;min-height:8rem}
button{font:inherit;padding:.5rem 1rem;margin:.6rem .5rem 0 0;border:1px solid #1c2430;border-radius:6px;background:#fff}
.oui{background:#14532d;border-color:#14532d;color:#fff}"""


def carte(p: dict) -> str:
    e = html.escape
    blocs = "".join(f'<p class="alerte">{e(a)}</p>' for a in p["alertes"])
    if p["statut"] == "erreur":
        blocs += '<p class="alerte">L\'envoi a échoué.</p>'
        actions = '<button class="oui" name="action" value="reessayer">Réessayer</button>'
    else:
        actions = '<button class="oui" name="action" value="envoyer">Envoyer</button><button name="action" value="refuser">Refuser</button>'
    bloque = " readonly" if p["statut"] == "erreur" else ""
    return f"""<article><h2>+{e(p["telephone"])} · {e(p["type"])}</h2><p class="client">{e(p["demande"] or "")}</p>
<p>{e(p["resume"])}</p>{blocs}<form method="post" action="/propositions/{p["id"]}">
<textarea name="texte" aria-label="Réponse au client"{bloque}>{e(p["reponse"])}</textarea>{actions}</form></article>"""


@app.get("/", response_class=HTMLResponse, dependencies=[Depends(equipe)])
def a_valider():
    with connexion() as c:
        lignes = c.execute(
            "SELECT p.*, (SELECT string_agg(m.texte, E'\\n' ORDER BY m.recu_le) FROM (SELECT * FROM messages_recus r"
            " WHERE r.telephone = p.telephone ORDER BY r.recu_le DESC LIMIT 3) m) AS demande"
            " FROM propositions p WHERE statut IN ('en_attente', 'erreur') ORDER BY cree_le"
        ).fetchall()
        perdus = c.execute(
            "SELECT telephone, texte FROM messages_recus WHERE NOT traite AND essais >= %s ORDER BY recu_le",
            (traitement.ESSAIS_MAX,),
        ).fetchall()
    echecs = "".join(
        f'<p class="alerte">Non traité, à reprendre à la main : +{html.escape(m["telephone"])} : {html.escape(m["texte"])}</p>'
        for m in perdus
    )
    corps = echecs + "".join(map(carte, lignes)) or "<p>Rien à valider.</p>"
    page = f'<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>À valider</title><style>{STYLE}</style><h1>Réponses à valider</h1>{corps}</html>'
    return HTMLResponse(
        page,
        headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'",
            "Cache-Control": "no-store",
        },
    )


@app.post("/propositions/{identifiant}", dependencies=[Depends(equipe), Depends(meme_site)])
def decider(
    identifiant: UUID,
    action: Annotated[Literal["envoyer", "refuser", "reessayer"], Form()],
    texte: Annotated[str, Form(max_length=4000)] = "",
):
    try:
        traitement.decider(str(identifiant), action, texte.strip() if action == "envoyer" else "")
    except traitement.Refus as e:
        raise HTTPException(409, str(e)) from e
    return RedirectResponse("/", 303)
