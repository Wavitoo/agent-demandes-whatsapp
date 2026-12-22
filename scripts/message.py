"""Simule un message WhatsApp entrant, signé comme le fait Meta.

Usage : python scripts/message.py "Bonjour, je cherche 2 tentes" [telephone]
"""

import hashlib
import hmac
import json
import sys
import urllib.request
import uuid
from pathlib import Path


def charge(texte: str, telephone: str, wamid: str) -> bytes:
    message = {"from": telephone, "id": wamid, "type": "text", "text": {"body": texte}}
    valeur = {"messaging_product": "whatsapp", "messages": [message]}
    return json.dumps(
        {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": valeur}]}]}
    ).encode()


if __name__ == "__main__":
    ENV = dict(
        li.split("=", 1)
        for li in (Path(__file__).parent.parent / ".env").read_text("utf-8").splitlines()
        if li and li[0] != "#"
    )
    corps = charge(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "33199000001", f"wamid.{uuid.uuid4().hex}")
    signature = hmac.new(ENV["WHATSAPP_SECRET"].encode(), corps, hashlib.sha256).hexdigest()
    requete = urllib.request.Request(  # noqa: S310
        f"http://127.0.0.1:{ENV.get('AGENT_PORT', 8020)}/whatsapp",
        corps,
        {"X-Hub-Signature-256": f"sha256={signature}"},
    )
    print(urllib.request.urlopen(requete).read().decode())  # noqa: S310
