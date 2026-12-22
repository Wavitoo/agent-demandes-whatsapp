#!/bin/sh
# Crée .env avec des secrets tirés au hasard. Ne remplace jamais un fichier existant.
set -eu
cd "$(dirname "$0")/.."
[ -e .env ] && { echo ".env existe déjà"; exit 0; }
umask 077
alea() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }
for v in DB_PASSWORD WHATSAPP_JETON WHATSAPP_SECRET WHATSAPP_VERIFICATION CRM_JETON MOT_DE_PASSE_EQUIPE; do echo "$v=$(alea)"; done > .env
sed -n '/^# Modèle/,$p' .env.example >> .env
echo ".env créé"
