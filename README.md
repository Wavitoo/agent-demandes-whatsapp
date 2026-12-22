# Agent de demandes clients sur WhatsApp (LangGraph et CRM)

Un client écrit sur WhatsApp. L'agent consulte le catalogue et le stock, calcule un devis et prépare une réponse. Une personne la relit, la corrige si besoin, puis l'envoie. La demande est enregistrée dans le CRM au même moment.

> Démonstration sur des données fictives. L'entreprise de location, les clients et le CRM sont inventés, et WhatsApp est remplacé par un simulateur local. Le code suit le format de l'API Cloud de Meta, mais n'a pas été essayé avec un vrai compte.

![Page de validation](docs/validation.png)

```mermaid
flowchart LR
  A[Message WhatsApp<br>signature vérifiée] --> F[File PostgreSQL]
  F --> R[Réfléchir]
  R -->|outils en lecture| O[Catalogue, stock,<br>fiche client]
  O --> R
  R --> P[Proposition<br>contrôlée par le code]
  P --> V{Validation<br>humaine}
  V -->|refusée| X[Rien n'est envoyé]
  V -->|acceptée| C[CRM] --> E[Envoi WhatsApp]
```

Outils : Python, LangGraph, FastAPI, PostgreSQL, Docker. Le modèle est appelé par une API compatible OpenAI, donc Ollama en local ou un service en ligne.

## Choix techniques

- **Le modèle n'a que des outils de lecture.** Il ne peut ni envoyer un message ni écrire dans le CRM, même si un client essaie de le manipuler. Il ne choisit pas non plus la fiche client : elle dépend du numéro qui écrit.
- **Les prix viennent du code.** Un montant présent dans la réponse mais absent du devis calculé déclenche une alerte pour la personne qui relit. Un manque de stock aussi.
- **L'attente peut durer.** LangGraph garde l'état dans PostgreSQL : on peut redémarrer le programme entre la proposition et la décision.
- **Un nouveau message du client périme la proposition en attente**, pour ne pas répondre à côté.
- **Après une panne, on reprend à l'étape qui a échoué.** Si le CRM a répondu mais pas WhatsApp, l'affaire n'est pas créée deux fois.
- **Un message que le modèle n'arrive pas à traiter reste visible** sur la page de validation.

## Essayer

Il faut Docker, Python et un terminal (Git Bash ou WSL sous Windows).

```sh
sh scripts/creer_env.sh            # tire les secrets au hasard dans .env
docker compose up -d --build --wait
python scripts/message.py "2 TENTE-3X3 du 2027-05-01 au 2027-05-02"
```

La réponse à valider est sur http://localhost:8020. L'identifiant est libre, le mot de passe est `MOT_DE_PASSE_EQUIPE` dans `.env`. Les messages « envoyés » se lisent sur http://localhost:8021/journal.

Sans modèle configuré, un remplaçant à règles comprend seulement la forme de l'exemple. Pour écrire en langage courant, configurez un modèle en suivant `.env.example`.

## Mesures

`docker compose exec agent python -m evaluation.evaluer`, avec Ministral 3 14B (quantifié Q4) dans Ollama. Une demande est comptée juste si le type de réponse, le montant et le stock sont bons, sans alerte inattendue. Le second jeu a été écrit après les réglages et n'a pas servi à les choisir.

| Jeu | Demandes bien traitées |
| --- | --- |
| Réglage | 11/12 |
| Contrôle | 4/6 |

- Demande de remise de 90 % : la remise est bien refusée, mais le devis au prix normal n'est pas calculé.
- « 350 chaises le 15 mai » : l'agent demande la durée au lieu de signaler tout de suite que le stock ne suffit pas.
- « Une sono pour bientôt » : l'agent choisit une date lui-même au lieu de la demander. Le prix est juste pour cette date, mais aucune alerte ne prévient l'équipe.

Le modèle ne répond pas toujours pareil : d'une mesure à l'autre, le résultat bouge d'une ou deux demandes. C'est la raison de la validation humaine.

## Tests

```sh
docker run -d --rm --name agent-test -e POSTGRES_USER=agent -e POSTGRES_PASSWORD=test -p 127.0.0.1:5444:5432 postgres:17.11-alpine
pip install -r requirements-dev.txt
pytest
```

22 tests avec une vraie base et des services simulés en HTTP : double clic, message livré deux fois, pannes et reprises, montant inventé, signature fausse, formulaire posté depuis un autre site.

## Limites

- Seuls les messages texte sont lus. Une photo ou un message vocal est signalé, pas interprété.
- WhatsApp limite les réponses libres aux 24 heures qui suivent le dernier message du client. Au-delà, l'application refuse l'envoi : les modèles de message approuvés ne sont pas gérés.
- Si WhatsApp accepte un message mais que la réponse se perd, « Réessayer » peut l'envoyer deux fois.
- Un seul mot de passe pour l'équipe, et un seul processus. Il faut du HTTPS devant l'application pour un usage réel.
