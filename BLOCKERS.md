# BLOCKERS — blocages rencontrés

## B1 — `git push` impossible (RÉSOLU le 2026-12-19)
- Constat : le dépôt distant `origin` est `https://github.com/votre-pseudo/agent-automation.git`, une URL d'exemple.
- Tentatives :
  1. après l'étape 1 : `Failed to connect to github.com port 443` (réseau indisponible à ce moment-là) ;
  2. après l'étape 8 : `remote: Repository not found` (le réseau répond, le dépôt n'existe pas).
- Non tenté volontairement : créer un dépôt, changer l'URL du remote ou pousser ailleurs — ce choix appartient à l'humain.
- Contournement : tous les commits (`etape 1` à `etape 8`) existent localement sur la branche `agent/build`.
- Résolution : l'humain a fourni l'URL `https://github.com/ghafour-benefys/ia-generative-projet` ; `origin` a été mis à jour et `agent/build` poussée.

## B2 — Aucun vrai LLM dans cet environnement (par conception)
- Ollama n'est pas installé et aucun modèle n'a été appelé, conformément aux consignes.
- Conséquence : les prompts, `run_eval.py` avec `LLM_BACKEND=ollama`, les 10 scénarios de bout en bout réels
  (section 20) et la comparaison de deux modèles (section 21, étape 8) restent à faire par l'humain.
