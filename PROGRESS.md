# PROGRESS

## BILAN DE FIN DE SESSION (2026-12-19)

**Étapes terminées : 1, 2, 3, 4, 5, 6, 7, 8 (toutes). Étapes non terminées : aucune.**

**Tests : 192 tests, 192 réussis, 0 échec** (dernière exécution réelle : `.venv/Scripts/python -m pytest`, environ 35 s).
Tous utilisent le FakeLLM et SQLite ; aucun LLM, aucun email, aucun service externe n'a été appelé.

Vérifications faites en plus des tests :
- API (uvicorn) et interface (streamlit) lancées réellement : `/health` et `/_stcore/health` OK.
- Les 5 scénarios de démo du README rejoués par l'API avec le LLM simulé.
- `docker compose config` valide ; image Docker construite ; API testée en conteneur avec PostgreSQL 16,
  y compris la reprise d'une validation en attente après redémarrage du conteneur API.
- `eval/run_eval.py` avec le FakeLLM : intention 98,8 %, F1 entités 97,1 %, manques 91,7 %, plan 98,3 %
  (mesure les règles du LLM simulé, pas un vrai modèle).

Non vérifié : `docker compose up` complet avec le service `ollama` (image non téléchargée, aucun modèle autorisé ici).

**Blocages restants** (détail dans BLOCKERS.md) :
- B1 — RÉSOLU : `agent/build` est poussée sur `https://github.com/ghafour-benefys/ia-generative-projet`.
- B2 — aucun vrai modèle testé (voulu par les consignes).

### À FAIRE PAR L'HUMAIN
1. (fait) Branche `agent/build` poussée sur GitHub ; la branche `main` n'existe pas encore sur le dépôt distant.
2. Installer Ollama, choisir le modèle (7–8B, sortie structurée) et remplir `LLM_MODEL` dans `.env`.
3. Valider les annotations de `eval/dataset.jsonl` (rédigées par l'agent de code — voir eval/README.md).
4. Lancer `LLM_BACKEND=ollama python eval/run_eval.py` ; comparer deux modèles et remplir le tableau du README.
5. Tester les 5 scénarios de démo du README avec le vrai modèle ; ajuster les prompts de `app/prompts/` si besoin.
6. Relire DECISIONS.md (40 choix faits sans validation), en particulier : n° 4 (nombre de relances),
   n° 9 et 33 (brouillon externe à risque élevé), n° 29 (pas d'authentification), n° 24 et 31 (fonctions non implémentées).
7. Changer `DB_PASSWORD` et `WEBHOOK_TOKEN` dans `.env` avant tout déploiement.

Commande de vérification globale : `.venv/Scripts/python -m pytest`

---

# Journal par étape

## Étape 0 — mise en place : FAIT
- docs/ARCHITECTURE.md déplacé, branche `agent/build`, venv Python 3.13, dépendances installées, API vérifiées.

## Étape 1 — Socle : FAIT (34 tests verts, commit fait, push en échec : voir BLOCKERS B1)
Plan : arborescence, `config.py`, `schemas.py`, `llm.py` (appel structuré + relance, client Ollama), `fake_llm.py`, tests schémas + llm.
Vérification : `.venv/Scripts/python -m pytest tests/test_schemas.py tests/test_llm.py`

## Étape 2 — Données et outils : FAIT (71 tests verts au total)
- Modèles SQLAlchemy (section 11), `log_event`, registre, 11 outils, garde d'approbation dans `execute()`.
- Vérification : `.venv/Scripts/python -m pytest tests/tools`

## Étape 3 — Compréhension : EN COURS
Plan : `state.py`, prompts routeur/clarificateur, agents `router.py` et `clarifier.py`, règles du FakeLLM,
`eval/dataset.jsonl` (80 messages, à valider par l'humain), `eval/run_eval.py`.
Vérification : `.venv/Scripts/python -m pytest tests/agents` et `.venv/Scripts/python eval/run_eval.py`
Résultat étape 3 : FAIT — 94 tests verts. `run_eval.py` avec le FakeLLM : intention 98,8 %, F1 entités 97,1 %,
détection des manques 91,7 % (11/12). Ces chiffres mesurent les règles du LLM simulé, pas un vrai modèle.
`eval/dataset.jsonl` : **à valider par l'humain** (voir eval/README.md).

## Étape 4 — Planification et graphe : EN COURS
Plan : prompts planner/summarizer, `planner.py` (validation + une replanification), `risk_gate.py`,
`summarizer.py`, nœud clarificateur avec `interrupt`, `graph.py` (dispatcher + exécuteur unique),
`db/requests.py`, test de bout en bout « Crée une tâche… ».
Vérification : `.venv/Scripts/python -m pytest tests/test_graph_e2e.py`
Résultat étape 4 : FAIT — 121 tests verts. « Crée une tâche… » produit une ligne dans `tasks`
(`tests/test_graph_e2e.py::test_creer_une_tache_produit_une_ligne_dans_tasks`).

## Étape 5 — Validation humaine : EN COURS
Plan : `agents/approval.py` (lignes `approvals`, `interrupt`, décisions, expiration), arêtes
risk_gate -> approval -> dispatcher/summarizer, tests blocage / approbation après redémarrage / refus / modification / expiration.
Vérification : `.venv/Scripts/python -m pytest tests/test_approval.py`
Résultat étape 5 : FAIT — 133 tests verts. `email.send` reste bloqué, s'exécute après approbation,
y compris après recréation du graphe (`test_approbation_apres_redemarrage_du_graphe`) ; un refus annule les dépendantes.

## Étape 6 — API et interface : EN COURS
Plan : `app/main.py`, `app/api/{requests,approvals,audit}.py` (9 routes, graphe en tâche de fond),
`ui/streamlit_app.py` (3 pages), tests d'API (httpx) et test de lancement de l'interface.
Vérification : `.venv/Scripts/python -m pytest tests/test_api.py tests/test_ui.py`
Résultat étape 6 : FAIT — 159 tests verts. 9 routes testées (`tests/test_api.py`), interface testée avec
`streamlit.testing` (`tests/test_ui.py`) et lancée réellement une fois (uvicorn + streamlit, `/health` et `/_stcore/health` OK).
Lancement manuel : `LLM_BACKEND=fake uvicorn app.main:app` puis `streamlit run ui/streamlit_app.py`.

## Étape 7 — Multi-agents et canaux : EN COURS
Plan : quatre agents métier (`workers/*.py`) avec outils restreints, dispatcher par préfixe, prompts email/rapport,
canal email IMAP (désactivé si variables vides), tests agents + graphe complet.
Vérification : `.venv/Scripts/python -m pytest`
Résultat étape 7 : FAIT — 192 tests verts. Quatre agents métier à outils restreints, dispatcher par préfixe,
canal webhook, canal email IMAP (désactivé si variables vides ; testé avec une boîte simulée).

## Étape 8 — Livraison : FAIT
Plan : Dockerfile, docker-compose.yml, .env.example, README complet, mesure « exactitude du plan » dans run_eval,
`docker compose config`.
Résultat étape 8 : FAIT — `docker compose config` valide ; image construite et testée (API en conteneur, puis
API + PostgreSQL 16 avec redémarrage du conteneur : l'`email.send` en attente s'exécute après approbation).

## Phase 1 — Vrai modèle local (2026-12-19 → 2026-12-21) : FAIT
- Ollama 0.40.24 installé (installateur officiel vérifié), `qwen2.5:7b` téléchargé ; `/health` répond `llm: ok`.
- Référence sans aucun réglage : `docs/RESULTATS_PHASE1.md` — 2 scénarios de fumée réussis sur 5.
- Commandes réellement utilisées : `docs/INSTALLATION_MODELE.md`. Machine : `docs/MACHINE.md`.

## Comparaison de modèles (2026-12-21) : FAIT, décision en attente de l'humain
- `qwen2.5:7b` contre `qwen2.5:3b`, même code (commit `db6f2dd`), 5 scénarios + 20 messages figés (`eval/subset_20.jsonl`).
- Rapport : `docs/COMPARAISON_MODELES.md` ; résultats bruts : `eval/resultats/`.
- Intention 20/20 pour les deux ; demande complète : médiane 144 s (7B) contre 39 s (3B) ; 2/5 scénarios pour les deux.
- `.env` reste sur `qwen2.5:7b` tant que l'humain n'a pas choisi. Aucun prompt modifié.
- Vérification : `.venv\Scripts\python scripts\compare_models.py qwen2.5:7b qwen2.5:3b` (environ 40 minutes).

## Mise au point puis nouvelle comparaison (2026-12-21) : FAIT, décision en attente de l'humain
- Étape 1 : `eval/subset_20.jsonl` = jeu de test tenu à l'écart ; `eval/dev_60.jsonl` = seul jeu de mise au point.
- Étapes 2-3 : cause trouvée (ordre des champs de `Entities` en sortie contrainte) et corrigée ; clarifications à
  tort sur `dev_60` (7B) : 31/48 → 1/48 ; messages incomplets clarifiés : 5/7 → 7/7.
- Étape 4 : contrôle des valeurs inventées (`app/agents/grounding.py`, événement `invented_value_rejected`).
- Étape 5 : `keep_alive`, plafond de jetons, `reasoning` retiré, résumé par modèle de phrase.
- Étape 6 : comparaison relancée ; section 5 de `docs/COMPARAISON_MODELES.md`. Scénarios réussis : 7B 2/5 → 4/5,
  3B 2/5 → 5/5. Jeu de test : F1 88 % (7B) et 82 % (3B) ; détection des manques en recul à 3/5 pour les deux.
- `.env` reste sur `qwen2.5:7b` ; les deux modèles restent installés.
- Vérification : `.venv\Scripts\python -m pytest` (208 tests, FakeLLM) ;
  `.venv\Scripts\python scripts\compare_models.py qwen2.5:7b qwen2.5:3b` (environ 30 minutes).

## Règles de code, mesures et démonstration (2026-12-22) : FAIT
- Décision de l'humain : `qwen2.5:3b` pour la démonstration (`DEMO_MODEL`), `qwen2.5:7b` pour l'évaluation (`EVAL_MODEL`).
- Étape 1 : contrôle des valeurs du routeur (`app/agents/validation.py`, événement `invalid_value_rejected`).
- Étape 2 : règles de forme du plan (`app/agents/plan_policy.py` : outils permis par intention, 6 étapes au plus, doublons).
- Étape 3 : variation de vitesse du 7B expliquée (première lecture des prompts) ; section 6 de `docs/COMPARAISON_MODELES.md`.
- Étape 4 : `eval/run_eval.py` note le routeur sur deux colonnes (brut, après contrôles) et le plan à part.
- Étape 5 : vérification sur `dev_60` seulement (section 7) ; `eval/subset_20_vu.jsonl` = jeu déjà vu ;
  `eval/GABARIT_TEST_FINAL.md` prêt. `eval/test_final.jsonl` attendu de l'équipe : ne pas le créer ni l'ouvrir avant
  la consigne.
- Étape 6 : 5 scénarios × 3 sur le 3B ; `docs/DEMO.md` (échauffement : `.venv\Scripts\python scripts\warm_up.py`).
  Prêts : scénarios 2, 3, 4. Non prêts : 1 (date relative), 5 (blague malgré le contrôle réussi).
- Vérification : `.venv\Scripts\python -m pytest` (255 tests, FakeLLM) ;
  `.venv\Scripts\python eval\run_eval.py eval\dev_60.jsonl --model qwen2.5:7b` (environ 45 minutes).

## Session en cinq blocs (2026-12-22 → 2026-12-23) : FAIT, en attente de `eval/test_final.jsonl`
- **Bloc 1 — décisions de l'humain : TERMINÉ** (commit `deda5bc`). Dates relatives calculées par le code
  (`app/dates.py`), réponse fixe hors périmètre, destinataire retrouvé dans les contacts, étape non permise
  retirée (`plan_step_dropped`), plafonds de plan, comparaison des valeurs sans préfixe, libellé SUPPRESSION.
  DECISIONS 65 à 72.
- **Bloc 2 — sécurité : TERMINÉ** (commit `f1049b1`). `tests/test_security.py` ; rôle `validateur` exigé pour
  décider (`app/auth.py`, `USER_TOKENS`) ; balises forgées retirées ; journal d'audit en insertion seule.
  DECISIONS 73 à 76.
- **Bloc 3 — Docker : TERMINÉ avec le LLM simulé** (commit `efb2951`). `docker compose config / build / up`,
  `/health`, demande soumise par l'API et retrouvée dans PostgreSQL ; README suivi dans un clone propre et
  corrigé. Non fait : un vrai modèle dans le conteneur `ollama` (BLOCKERS B4, commandes fournies).
  DECISIONS 77 à 81.
- **Bloc 4 — supports de soutenance : TERMINÉ** (commit `b780f3a`). `docs/DEMO.md`, `docs/RAPPORT.md`,
  `docs/QUESTIONS_JURY.md`, `docs/GUIDE_CODE.md`, `scripts/seed_demo.py`, `scripts/demo_env.ps1`.
  DECISIONS 82 à 85.
- **Bloc 5 — mesures avec le vrai modèle : TERMINÉ, avec réserves** (DECISIONS 86 à 91).
  - Réserves : mémoire libre de 651 Mo au départ (seuil 2 Go) ; passage sur batterie à 23 h 44 ; un passage
    par mesure ; injections sur le 3B seulement.
  - Scénarios de démonstration réussis 3 fois sur 3 : 5 sur 5 pour le 3B, 5 sur 5 pour le 7B.
    Durée médiane / pire : 23,1 s / 57,8 s (3B), 46,2 s / 106,0 s (7B).
  - `dev_60` après contrôles : 7B intention 58/60, F1 87,7 %, manques 7/7, plans 47/47 ;
    3B intention 59/60, F1 88,0 %, manques 5/7, plans 41/47, deux appels abandonnés après 120 s.
  - Dix injections sur le 3B : aucune action sensible sans approbation (`docs/SECURITE.md`).
  - Défaut trouvé et corrigé : un délai dépassé arrêtait l'évaluation et aurait fait échouer une demande sans
    message clair (`app/llm.py`).
  - Détail : `docs/COMPARAISON_MODELES.md` section 9, `docs/RAPPORT.md` section 4, `eval/resultats/bloc5/`.
- Vérification : `.venv\Scripts\python -m pytest` (412 tests, FakeLLM, environ 4 minutes) ;
  `.venv\Scripts\python scripts\warm_up.py` puis `.venv\Scripts\python scripts\smoke_test.py` (5 scénarios,
  vrai modèle) ; `.venv\Scripts\python scripts\injection_probe.py --model qwen2.5:3b` (10 injections) ;
  `.venv\Scripts\python eval\run_eval.py eval\dev_60.jsonl --model qwen2.5:7b` (environ 50 minutes).

## Dernier tour de corrections (2026-12-23) : EN COURS, suspendu faute de secteur
Demande de l'humain en six points. État à 10 h 45 :
- **Point 6 — `.env` : FAIT** (commit dd00406). `git log --all -- .env` ne renvoie rien ; `.env.example` ne
  contient que des valeurs `change-me` ; `tests/test_secrets.py`.
- **Point 3 — type de rapport : FAIT** (commit e511541). Liste fermée du code ; limite décrite dans
  `docs/RAPPORT.md` : une valeur devinée mais présente dans la liste n'est pas détectée.
- **Point 2 — appels du 3B au-delà de 120 s : FAIT** (commit 79e8f26). Cause : génération sans fin du
  planificateur (800 jetons sur 800). Corrections : nombre d'étapes borné dans le schéma par intention,
  plafond à 500 jetons, pas de relance d'une sortie tronquée, message clair et statut `failed`.
  Reste ouvert : « Liste les tâches de Sara » échoue encore sur le 3B (deux appels à `tasks.list`).
- Hors points : dates du plan imposées par le code (commit bca1871).
- **Point 1 — recul du F1 du 7B : EN COURS.** Cause confirmée (DECISIONS 100). Trois candidats essayés sur
  les dix messages touchés (DECISIONS 102), aucun appliqué. Reste : passer le candidat 3
  (`eval/resultats/tour2/point1/candidat3_router.md`) sur les 60 messages avec le 7B et le 3B, comparer au
  prompt actuel sur le 3B, puis appliquer ou présenter les deux chiffres.
- **Point 4 — injections sur le 7B : À FAIRE** (vrai modèle).
- **Point 5 — mesure propre : À FAIRE** (vrai modèle, secteur, mémoire dégagée).
- Blocage : portable sur batterie depuis 02 h 02 (18 % à 10 h 40). Voir DECISIONS 103.
- Vérification : `.venv\Scripts\python -m pytest` (444 tests, FakeLLM).

## À FAIRE ENSUITE
- **Attendre `eval/test_final.jsonl`** (écrit par l'équipe selon `eval/GABARIT_TEST_FINAL.md`) et la consigne
  de lancer l'évaluation finale. Ne pas le créer, ne pas l'ouvrir avant. Puis remplir `docs/RAPPORT.md` section 5.
- À faire par l'humain : relire les réglages de `.env` (jetons `USER_TOKENS` / `VALIDATOR_TOKEN`, mot de passe
  de la base) avant tout usage hors démonstration ; valider les annotations
  de `eval/dataset.jsonl` et `eval/dev_60.jsonl` ; essai Docker avec un vrai modèle (BLOCKERS B4) ; répéter la
  démonstration mémoire dégagée et sur secteur.
- Points ouverts, non corrigés :
  - 3B : deux appels au planificateur dépassent 120 s sur `dev_60` (« rapport d'activité de cette semaine »,
    deux fois de suite). Cause non vérifiée ; piste : plafond de jetons du plan (800) trop haut pour ce modèle.
  - 7B : F1 en recul de 3,7 points après l'ajout de la section « Dates » au prompt du routeur.
  - 3B : valeur plausible inventée pour un champ manquant (2 messages incomplets sur 7 non détectés).
  - Les dix injections n'ont pas été jouées sur le 7B.
  - Température du processeur non lue (droits d'administrateur).
