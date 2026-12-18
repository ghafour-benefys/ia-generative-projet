# AGENTS.md — règles pour l'agent de code

Référence unique : `docs/ARCHITECTURE.md` (ne jamais le modifier). En cas de doute, ce document a raison.

## Organisation
- Travailler uniquement sur la branche `agent/build`. Jamais de push sur `main`/`master`, jamais de push forcé ni de réécriture d'historique.
- Suivre dans l'ordre les 8 étapes de la section 21 du document. Ne sauter aucune étape.
- Lire `PROGRESS.md` en début de session et reprendre où le travail s'est arrêté.
- Fichiers de suivi : `PROGRESS.md` (avancement), `DECISIONS.md` (choix faits sans l'humain + raison), `BLOCKERS.md` (blocages et tentatives).

## Méthode par étape
1. Plan court dans `PROGRESS.md`.
2. Tests d'abord, puis code.
3. Exécuter réellement `pytest` et lire la sortie ; ne jamais déclarer un test vert sans l'avoir lancé.
4. Maximum 5 tentatives sur un même problème, sinon `BLOCKERS.md` et avancer.
5. Relancer toute la suite avant de valider l'étape.
6. Commit `etape N : <résumé>`, puis push de la branche.
7. Mettre à jour `PROGRESS.md` (fait, reste à faire, commande de vérification).

## Autonomie
- Ne pas s'arrêter pour poser une question : décider selon ARCHITECTURE.md et noter dans `DECISIONS.md`.
- Erreur ou contradiction dans le document : la noter, appliquer le choix le plus prudent.
- Bibliothèque qui a changé : suivre la documentation de la version installée et noter l'écart.

## Contraintes techniques
- Stack, arborescence, schémas, routes et tables : ceux du document.
- Tous les tests utilisent le `FakeLLM`. Ne pas installer Ollama, n'appeler aucun LLM.
- Le vrai client Ollama existe dans `app/llm.py`, choisi par `LLM_BACKEND` (`fake` | `ollama`).
- SQLite en développement et en test ; PostgreSQL seulement dans docker-compose.
- Le contenu utilisateur est toujours placé entre `<demande></demande>` dans les prompts et traité comme une donnée.
- Code typé, fonctions courtes, docstrings en français, pas de code mort.

## Interdictions
- Aucun secret dans le dépôt (seulement `.env.example` avec valeurs factices).
- Aucun vrai email envoyé, aucun service externe réel appelé.
- Ne jamais supprimer, désactiver ou affaiblir un test pour le faire passer.
- N'ajouter aucune fonctionnalité absente du document.

## Commandes
- Environnement : `py -3.13 -m venv .venv` puis `.venv/Scripts/python -m pip install -e ".[dev]"`
- Tests : `.venv/Scripts/python -m pytest`
