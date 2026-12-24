# BLOCKERS — blocages rencontrés

## B1 — `git push` impossible (RÉSOLU le 2026-12-19)
- Constat : le dépôt distant `origin` est `https://github.com/votre-pseudo/agent-automation.git`, une URL d'exemple.
- Tentatives :
  1. après l'étape 1 : `Failed to connect to github.com port 443` (réseau indisponible à ce moment-là) ;
  2. après l'étape 8 : `remote: Repository not found` (le réseau répond, le dépôt n'existe pas).
- Non tenté volontairement : créer un dépôt, changer l'URL du remote ou pousser ailleurs — ce choix appartient à l'humain.
- Contournement : tous les commits (`etape 1` à `etape 8`) existent localement sur la branche `agent/build`.
- Résolution : l'humain a fourni l'URL `https://github.com/ghafour-benefys/ia-generative-projet` ; `origin` a été mis à jour et `agent/build` poussée.

## B2 — Aucun vrai LLM dans cet environnement (RÉSOLU le 2026-12-21)
- Ollama n'est pas installé et aucun modèle n'a été appelé, conformément aux consignes.
- Conséquence : les prompts, `run_eval.py` avec `LLM_BACKEND=ollama`, les 10 scénarios de bout en bout réels
  (section 20) et la comparaison de deux modèles (section 21, étape 8) restent à faire par l'humain.

## B3 — Téléchargement du modèle `qwen2.5:7b` interrompu (RÉSOLU le 2026-12-21)
- Contexte : Ollama 0.40.24 est installé et répond sur `http://localhost:11434`. Seul le modèle manque.
- Tentative 1 (11 h 33 → 15 h 07) : `ollama pull qwen2.5:7b` →
  `Error: max retries exceeded: read tcp 192.168.119.59:57852->172.64.190.1:443: wsarecv: An existing connection was forcibly closed by the remote host.`
- Tentative 2 (15 h 09 → 15 h 23) : même commande →
  `Error: max retries exceeded: Get "https://…r2.cloudflarestorage.com/ollama/docker/registry/v2/blobs/sha256/2b/2bada8a7…": read tcp 192.168.119.59:60115->172.64.190.1:443: wsarecv: A connection attempt failed because the connected party did not properly respond after a period of time`
- Cause constatée dans le journal Windows (Kernel-Power, événement 506) : le PC est entré 7 fois en veille moderne
  pendant le téléchargement — capot fermé (11 h 45, 12 h 56, 15 h 27), bouton d'alimentation (11 h 45),
  inactivité (12 h 37), « Austerity Battery Drain Budget Exceeded » (13 h 11), veille demandée (16 h 34).
  À 16 h 35 la batterie est à 7 %, non branchée. Le Wi-Fi a aussi changé de réseau deux fois.
- Aggravant : à chaque échec Ollama repart de 292 Mo sur 4,7 Go (l'avancement des 16 segments n'est pas conservé).
  À ~1 Mo/s il faut environ 75 minutes **sans aucune veille**.
- Non tenté volontairement : modifier les réglages d'alimentation de Windows, télécharger le modèle depuis
  une autre source que le registre officiel d'Ollama. Troisième tentative non lancée : batterie à 7 %.
- Ce qu'il faut de l'humain : brancher le PC sur secteur, laisser le capot ouvert, rester sur un seul réseau
  Wi-Fi pendant ~1 h 15, puis relancer `ollama pull qwen2.5:7b` (ou demander à l'agent de continuer).
- Reste à faire ensuite : test JSON direct, `/health`, `scripts/smoke_test.py`, `docs/RESULTATS_PHASE1.md`.
- Résolution (2026-12-21) : PC branché sur secteur et maintenu éveillé ; la 4e exécution de `ollama pull qwen2.5:7b`
  (la 3e avait été arrêtée à la demande de l'humain) s'est terminée en 28 minutes à 3–5 Mo/s. B2 est levé du même coup :
  Ollama 0.40.24 et `qwen2.5:7b` sont installés, premiers résultats dans `docs/RESULTATS_PHASE1.md`.

## B4 — Vrai modèle dans le conteneur `ollama` (RÉSOLU le 2026-12-24)
- Ce qui est vérifié : `docker compose config`, `build`, `up -d` (quatre services `Up`), `/health`, une demande
  soumise par l'API puis approuvée, lignes présentes dans PostgreSQL, reprise d'une demande en attente après
  redémarrage du conteneur `api`, conteneur `ollama` joint par l'API (`http://ollama:11434`, version 0.40.25, aucun
  modèle dedans), `scripts/seed_demo.py` dans le conteneur. Le tout avec `LLM_BACKEND=fake`, dans un clone propre
  du dépôt (décision 78). L'image `ollama/ollama` (3,3 Go) est restée sur la machine ; la pile de test a été retirée.
- Ce qui ne l'est pas : un vrai modèle exécuté **dans** le conteneur `ollama`. Raisons : le modèle doit être
  retéléchargé dans le volume Docker (1,9 Go pour `qwen2.5:3b`, 4,7 Go pour `qwen2.5:7b`, à environ 1,3 Mo/s
  ce jour-là), et la machine virtuelle de Docker Desktop est limitée à 7,7 Go de mémoire sur ce poste : le 7B
  (4,6 Go mesurés) y serait à l'étroit, et Docker ouvert pénalise les mesures faites avec l'Ollama de Windows.
- Aucune tentative échouée : c'est un essai non lancé, pas une panne.
- Commandes à lancer par l'humain, dans le dossier du projet, et résultat attendu de chacune :

| # | Commande | Résultat attendu |
|---|---|---|
| 1 | Dans `.env` : `LLM_BACKEND=ollama`, `LLM_MODEL=qwen2.5:3b`, `OLLAMA_PORT=11435` (11434 est pris par l'Ollama de Windows), `UI_PORT=8601` si 8501 est encore pris par un autre projet | — |
| 2 | `docker compose config --quiet` | n'affiche rien, code de sortie 0 |
| 3 | `docker compose up -d --build` | quatre lignes `Started` ou `Running` : `ollama`, `db` (puis `Healthy`), `api`, `ui` |
| 4 | `docker compose ps` | quatre services à l'état `Up` ; `db` marqué `(healthy)` |
| 5 | `docker compose exec ollama ollama pull qwen2.5:3b` | se termine par `success` (environ 25 minutes à 1,3 Mo/s) |
| 6 | `docker compose exec ollama ollama list` | une ligne `qwen2.5:3b` |
| 7 | `curl http://localhost:8000/health` | `{"api":"ok","db":"ok","llm":"ok"}` |
| 8 | Ouvrir <http://localhost:8501> (ou 8601), page Assistant, taper `Crée une tâche pour Sara : relancer le client Atlas avant vendredi` | après une à deux minutes la première fois : statut « terminée », étape `tasks.create` cochée |
| 9 | `docker compose exec db psql -U agent -d agent -c "select title, assignee, due_date from tasks;"` | une ligne : la tâche, responsable Sara, échéance le prochain vendredi |
| 10 | `docker compose down` | les quatre conteneurs sont retirés ; les données restent dans les volumes |

- Si l'étape 3 affiche `port is already allocated` : changer le port indiqué dans `.env` (`API_PORT`, `UI_PORT`,
  `OLLAMA_PORT`) et relancer.
- Si l'étape 7 répond `"llm":"unavailable"` : le modèle n'est pas encore téléchargé (étape 5) ou `LLM_MODEL` ne porte
  pas le même nom que dans `ollama list`.
- Résolution (2026-12-24) : `qwen2.5:3b` tourne dans le conteneur `ollama` avec PostgreSQL ; six scénarios sur six
  réussis par l'API, modèle chaud, et reprise après redémarrage de l'API vérifiée. Ports utilisés : API 8010,
  interface 8601, Ollama 11435.
  - Première demande à froid : échouait (chargement de 183 s pour un délai de 120 s par appel). Corrigé le même
    jour : l'API échauffe le modèle à son démarrage (DECISIONS 125).
  - Correction de l'étape 7 : `/health` répond `"llm":"ok"` même si le modèle n'est pas téléchargé.
  - Détail : `docs/TEST_DOCKER_VRAI_MODELE.md`.
