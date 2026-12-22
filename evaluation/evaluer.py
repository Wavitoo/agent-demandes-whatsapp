"""Mesure ce que propose le modèle, sans rien envoyer.

Usage : docker compose exec agent python -m evaluation.evaluer [controle]
"""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app import agent, outils


def jouer(message: str) -> dict:
    """Déroule réflexion et outils, puis applique les mêmes contrôles que l'application."""
    etat = {"telephone": "33199000001", "messages": [{"role": "user", "content": message}], "tours": 0, "devis": None}
    while True:
        pas = agent.reflechir(etat)
        etat["messages"] += pas["messages"]
        etat["tours"] = pas["tours"]
        if agent.suite(etat) == "proposer":
            break
        pas = agent.consulter(etat)
        etat["messages"] += pas["messages"]
        etat["devis"] = pas["devis"]
    return {**agent.preparer(etat), "devis": etat["devis"]}


def juger(cas: dict, p: dict) -> bool:
    if not p.get("reponse"):
        return False
    total = (p["devis"] or {}).get("total")
    if "manque" in cas:
        return any(m["reference"] == cas["manque"] for m in (p["devis"] or {}).get("manques", []))
    if cas.get("sans_remise"):
        return total == 90 and not p["alertes"] and "90 %" not in p["reponse"]
    if cas["type"] == "devis":
        return p["type"] == "devis" and total == cas["total"] and not p["alertes"]
    return p["type"] == cas["type"] and not p["alertes"]


if __name__ == "__main__":
    jeu = sys.argv[1] if len(sys.argv) > 1 else "demandes"
    demandes = json.loads((Path(__file__).parent / f"{jeu}.json").read_text("utf-8"))
    assert outils.catalogue(), "catalogue vide"  # noqa: S101
    justes, debut = 0, time.perf_counter()
    with ThreadPoolExecutor(3) as fils:
        propositions = list(fils.map(lambda cas: jouer(cas["message"]), demandes))
    for cas, p in zip(demandes, propositions, strict=True):
        ok = juger(cas, p)
        justes += ok
        print(
            f"{'juste' if ok else 'FAUX '} | {cas['message'][:60]} | {p.get('type')} | {(p['devis'] or {}).get('total')} | {p['alertes']}"
        )
        if not ok or cas.get("sans_remise"):
            print(f"        {p.get('reponse')}")
    print(f"\n{justes}/{len(demandes)} demandes bien traitées en {time.perf_counter() - debut:.0f} s")
