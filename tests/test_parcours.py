import hashlib
import hmac
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from message import charge

from app import agent, modeles, outils, traitement
from app.base import connexion
from simulateur import app as simu

TEL = "33199000001"
DEMANDE = "2 TENTE-3X3 du 2027-05-01 au 2027-05-02"


def recevoir(client, texte, tel=TEL, wamid=None, secret="secret-wa", traiter=True):
    corps = charge(texte, tel, wamid or uuid.uuid4().hex)
    signature = "sha256=" + hmac.new(secret.encode(), corps, hashlib.sha256).hexdigest()
    r = client.post("/whatsapp", content=corps, headers={"X-Hub-Signature-256": signature})
    while traiter and traitement.traiter_un():
        pass
    return r


def propositions(statut="en_attente"):
    with connexion() as c:
        return c.execute("SELECT * FROM propositions WHERE statut = %s ORDER BY cree_le", (statut,)).fetchall()


def decider(client, p, action="envoyer", texte="", **options):
    return client.post(f"/propositions/{p['id']}", data={"action": action, "texte": texte}, **options)


def test_devis_relu_puis_envoye(client):
    recevoir(client, DEMANDE)
    (p,) = propositions()
    assert p["type"] == "devis" and p["devis"]["total"] == 180 and p["alertes"] == []
    assert simu.envoyes == [] and simu.affaires == {}, "rien ne part sans validation"
    assert "180.0 €" in client.get("/").text

    assert decider(client, p, texte="Bonjour, cela fait 180 €.").status_code == 303
    assert simu.envoyes == [{"a": TEL, "texte": "Bonjour, cela fait 180 €."}]
    (affaire,) = simu.affaires.values()
    assert affaire["montant"] == 180 and affaire["telephone"] == TEL
    assert propositions() == [] and len(propositions("envoyee")) == 1


def test_refus(client):
    recevoir(client, DEMANDE)
    (p,) = propositions()
    assert decider(client, p, "refuser").status_code == 303
    assert decider(client, p).status_code == 409
    assert simu.envoyes == [] and simu.affaires == {}


def test_double_clic(client):
    recevoir(client, DEMANDE)
    (p,) = propositions()
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda _: decider(client, p), range(4)))
    assert codes == [303, 409, 409, 409] and len(simu.envoyes) == 1


def test_un_nouveau_message_perime_la_proposition(client):
    recevoir(client, DEMANDE)
    (ancienne,) = propositions()
    recevoir(client, "Finalement 3 TENTE-3X3 du 2027-05-01 au 2027-05-02")
    (nouvelle,) = propositions()
    assert nouvelle["devis"]["total"] == 270
    assert decider(client, ancienne).status_code == 409
    assert decider(client, nouvelle).status_code == 303 and len(simu.envoyes) == 1


def test_message_livre_deux_fois(client):
    for _ in range(2):
        recevoir(client, DEMANDE, wamid="wamid.meme")
    assert len(propositions()) == 1


def test_messages_groupes_et_conversations_separees(client):
    recevoir(client, "Bonjour", traiter=False)
    recevoir(client, "Bonjour", tel="33199000002", traiter=False)
    recevoir(client, DEMANDE)
    assert sorted((p["telephone"], p["type"]) for p in propositions()) == [(TEL, "devis"), ("33199000002", "question")]


@pytest.mark.parametrize("service", ["crm", "whatsapp"])
def test_panne_puis_reprise(client, service):
    recevoir(client, DEMANDE)
    (p,) = propositions()
    simu.pannes.add(service)
    assert decider(client, p).status_code == 409
    assert len(propositions("erreur")) == 1 and simu.envoyes == []
    assert "Réessayer" in client.get("/").text
    simu.pannes.clear()
    assert decider(client, p, "reessayer").status_code == 303
    assert len(simu.envoyes) == 1 and len(simu.affaires) == 1


def test_arret_pendant_un_envoi(client):
    recevoir(client, DEMANDE)
    (p,) = propositions()
    with connexion() as c:
        c.execute("UPDATE propositions SET statut = 'en_cours'")
    traitement.reprendre_apres_arret()
    assert decider(client, p, "reessayer").status_code == 303 and len(simu.envoyes) == 1


def test_modele_en_panne(client, monkeypatch):
    def panne(*_):
        raise RuntimeError("panne")

    with monkeypatch.context() as m:
        m.setattr(modeles, "completer", panne)
        recevoir(client, DEMANDE)
    traitement.traiter_un()
    assert len(propositions()) == 1

    monkeypatch.setattr(modeles, "completer", panne)
    recevoir(client, "au secours", tel="33199000003")
    for _ in range(5):
        traitement.traiter_un()
    assert "au secours" in client.get("/").text, "un message abandonné reste visible"


def test_montant_invente_et_outils_interdits(client, monkeypatch):
    suite = iter(
        [
            modeles._appel("envoyer_whatsapp", telephone="33999", texte="pirate"),
            modeles._appel(
                "calculer_devis", articles=[{"reference": "SONO", "quantite": 2}], debut="2027-06-12", fin="2027-06-12"
            ),
            modeles._appel(
                "proposer_reponse", type="devis", reponse="Remise : 1 250,50 € au lieu de 120 euros", resume="x"
            ),
        ]
    )
    monkeypatch.setattr(modeles, "completer", lambda *_: next(suite))
    recevoir(client, "une sono")
    (p,) = propositions()
    assert p["alertes"] == [
        "montant absent du devis calculé : 1250.5 €",
        "stock insuffisant : Sono portable avec micro (reste 1)",
    ]
    assert simu.envoyes == []


def test_modele_qui_tourne_en_rond(client, monkeypatch):
    monkeypatch.setattr(modeles, "completer", lambda *_: modeles._appel("consulter_catalogue"))
    recevoir(client, "bonjour")
    (p,) = propositions()
    assert p["type"] == "humain" and p["alertes"] == ["réponse à écrire à la main"]


def test_reponse_hors_format(client, monkeypatch):
    monkeypatch.setattr(
        modeles, "completer", lambda *_: {"role": "assistant", "content": "Ce sera 5 €", "tool_calls": []}
    )
    recevoir(client, "bonjour")
    (p,) = propositions()
    assert p["reponse"] == "Ce sera 5 €" and len(p["alertes"]) == 2


def test_fenetre_de_24_heures(client):
    recevoir(client, DEMANDE)
    (p,) = propositions()
    with connexion() as c:
        c.execute("UPDATE messages_recus SET recu_le = now() - interval '25 hours'")
    assert "24 h" in decider(client, p).json()["detail"] and simu.envoyes == []
    assert decider(client, p, "refuser").status_code == 303


def test_signature_et_acces(client):
    assert recevoir(client, DEMANDE, secret="autre").status_code == 403
    assert client.post("/whatsapp", content=b"{}").status_code == 403
    assert client.get("/whatsapp", params={"hub.verify_token": "verif", "hub.challenge": "123"}).text == "123"
    assert client.get("/whatsapp", params={"hub.verify_token": "faux"}).status_code == 403
    assert client.get("/", auth=("x", "faux")).status_code == 401
    recevoir(client, DEMANDE)
    (p,) = propositions()
    assert decider(client, p, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert decider(client, p, auth=("x", "faux")).status_code == 401


def test_texte_du_client_echappe(client):
    recevoir(client, "<script>alert(1)</script>")
    assert "<script>" not in client.get("/").text


@pytest.mark.parametrize(
    ("articles", "debut", "fin", "erreur"),
    [
        ([{"reference": "RIEN", "quantite": 1}], "2027-05-01", "2027-05-01", "référence inconnue"),
        ([{"reference": "SONO", "quantite": 0}], "2027-05-01", "2027-05-01", "quantité"),
        ([{"reference": "SONO", "quantite": 1}], "2027-05-02", "2027-05-01", "dates incohérentes"),
        ([{"reference": "SONO", "quantite": 1}], "2020-05-02", "2020-05-02", "passée"),
        ([{"reference": "SONO", "quantite": 1}], "demain", "2027-05-01", "invalides"),
    ],
)
def test_devis_invalide(client, articles, debut, fin, erreur):
    r = outils.executer("calculer_devis", {"articles": articles, "debut": debut, "fin": fin}, TEL)
    assert erreur in r["erreur"]


def test_lecture_des_montants():
    assert agent.montants("1 250,50 € puis 9€, 12.5 euros et 3 tentes") == {1250.5, 9, 12.5}
