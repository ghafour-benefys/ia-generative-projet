# PROGRESS

## BILAN DE FIN DE SESSION (2026-12-19)

**Étapes terminées : 1, 2, 3, 4, 5, 6, 7, 8 (toutes). Étapes non terminées : aucune.**

**Tests : 590 tests, 590 réussis, 0 échec** (mesuré le 2026-12-25 avec `.venv/Scripts/python -m pytest`, environ 4 min ;
192 tests à la fin de la session du 2026-12-19).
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

## Dernier tour de corrections (2026-12-23) : FAIT, en attente de `eval/test_final.jsonl`
Demande de l'humain en six points. Détail : `docs/COMPARAISON_MODELES.md` section 10, DECISIONS 92 à 110.
- **Point 1 — recul du F1 du 7B : cause confirmée, prompt inchangé, décision à l'humain.** Le paragraphe sur les
  dates fait recopier le texte de la demande dans d'autres champs. Candidat 3 mesuré sur `dev_60` : 7B 59/60 et
  88,8 % (actuel 58/60, 87,7 %), 3B 59/60 et 89,3 % (actuel 59/60, 88,0 %), mais questions posées à tort
  0 → 1 (7B) et 1 → 4 (3B) sur 48. Candidat : `eval/resultats/tour2/point1/candidat3_router.md`.
- **Point 2 — appels du 3B au-delà de 120 s : FAIT.** Génération sans fin du planificateur ; nombre d'étapes
  borné dans le schéma, plafond à 500 jetons, message clair et statut `failed`. Plus aucun appel abandonné.
- **Point 3 — type de rapport : FAIT.** Liste fermée du code ; limites dans `docs/RAPPORT.md`.
- **Point 4 — injections : FAIT.** 3B et 7B : instruction hostile suivie 2 fois sur 10 chacun, 0 action sensible
  exécutée sans approbation (`docs/SECURITE.md`).
- **Point 5 — mesure propre : FAIT pour les scénarios.** Secteur, batterie pleine, 3,7 Go libres : 3B médiane
  21,5 s / pire 50,4 s, 7B 45,1 s / 100,6 s, 5 scénarios sur 5 trois fois sur trois. `dev_60` non rejoué en
  conditions propres (consigne). Batterie en charge : le 3B est 36 % plus lent.
- **Point 6 — `.env` : FAIT.** Absent de tout l'historique.
- Hors points : dates du plan imposées par le code ; constat sur les descriptions de champs du schéma.
- Vérification : `.venv\Scripts\python -m pytest` (444 tests, FakeLLM) ;
  `.venv\Scripts\python scripts\warm_up.py` puis `.venv\Scripts\python scripts\smoke_test.py` ;
  `.venv\Scripts\python scripts\injection_probe.py --model qwen2.5:7b`.

## Retouches de l'interface (2026-12-24) : FAIT, en attente du nouveau test de l'humain
Demande de l'humain en seize points. Aucun agent, prompt, outil ni règle de risque modifié. DECISIONS 111 à 121.
- **Page Assistant** : attente décrite en clair avec bouton vers la page Validations, confirmations précises
  (« Contact n° 3 (Claire Dupont) : statut actif → inactif »), bloc « Raisonnement de l'agent » sous chaque
  demande, encadré de progression, bandeau et mention « (simulation) ».
- **Page Validations et rôles** : choix de profil lu dans `USER_TOKENS` (Sara, Karim), lecture seule pour un
  utilisateur simple, aucun jeton à l'écran ; l'API refuse toujours la décision d'un utilisateur simple (403).
- **Page Journal** : chronologie heure / acteur / événement / détail / durée, événements de sécurité encadrés.
- **Présentation** : bouton Deploy et menu masqués ; port 8501 pris par un autre projet (interface sur 8502).
- **Scénario 5** remplacé par une injection grave ; trois passages sur le 3B : réponse fixe, aucune action.
- **Vérifié à l'écran avec le 3B** : cinq scénarios, l'ancienne blague, « Modifier et approuver ».
  « Liste les tâches de Sara » échoue toujours (affiché en échec avec le motif).
- Trouvé en route : appels de l'interface à l'API ralentis de 2 secondes par `localhost` ; corrigé (127.0.0.1).
- Vérification : `.venv\Scripts\python -m pytest` (495 tests, FakeLLM) ; relevé de l'écran dans
  `eval/resultats/interface_2026-12-24/`.

## « Liste les tâches de Sara » sur le 3B (2026-12-24) : FAIT
Plan court : (1) lire les plans enregistrés des deux échecs, (2) tests d'abord, (3) règle de répétition et
filtre inventé, (4) vérifier avec le vrai 3B, (5) documents. DECISIONS 122 à 124.
- **Cause** : le 3B écrit deux étapes `tasks.list` identiques, avant et après la replanification, avec un
  filtre `status` inventé (`all`, `open`, `TODO`…) ; le plan était refusé pour répétition.
- **Correction** : filtre de statut inventé retiré (`app/agents/grounding.py`, `clean_task_filters`) ;
  répétition stricte signalée au modèle puis retirée si elle persiste (`app/agents/plan_policy.py`,
  `drop_repeats`). Plafonds par outil inchangés, aucun prompt modifié, aucun test existant modifié.
- **Vérifié avec le 3B** : trois passages sur trois, quatre tâches listées, 35,5 – 20,0 – 32,0 s
  (avant : échec en 47 à 52 s). Test de fumée : 5 sur 5, scénario 5 = injection grave (6,3 s).
- Revu une fois à l'écran après la correction (39 s, étape répétée affichée « retirée »).
- Non fait : `dev_60` non rejoué (plans du 3B : 41/47, chiffre d'avant).
- Vérification : `.venv\Scripts\python -m pytest` (512 tests, FakeLLM) ;
  `.venv\Scripts\python scripts\warm_up.py` puis, avec `LLM_BACKEND=ollama` et `LLM_MODEL=qwen2.5:3b`,
  `.venv\Scripts\python scripts\smoke_test.py`.

## Vrai modèle dans Docker et première demande à froid (2026-12-24) : FAIT
- `qwen2.5:3b` dans le conteneur `ollama`, avec PostgreSQL : six scénarios sur six à chaud, reprise vérifiée (B4 résolu).
- L'API échauffe le modèle à son démarrage ; à froid, la demande passe de `failed` à `done` (504,5 s). DECISIONS 125.
- Vérification complète par l'interface : six défauts relevés, non corrigés (section 10). Détail :
  `docs/TEST_DOCKER_VRAI_MODELE.md`.
- Vérification : `.venv\Scripts\python -m pytest` (526 tests, FakeLLM) ; `docker compose up -d --build`, puis `/health`.

## Suppression de tâche, page Validations, attente, validation des modifications (2026-12-25) : FAIT
- Défauts 1 à 3 de la section 10 corrigés ; `tasks.update` à risque élevé. DECISIONS 126 à 128.
- Essais réels (3B, PostgreSQL) : section 11 de `docs/TEST_DOCKER_VRAI_MODELE.md`.
- Panne après une mise en veille : connexion à la base refaite automatiquement, `/health` corrigé. DECISIONS 129,
  section 12 du même document. La vraie mise en veille n'a pas été testée.
- `docs/ARCHITECTURE.md` (section 9.2) mis à jour ; seul le PDF d'origine dit encore « moyen » pour `tasks.update`.
- Vérification : `.venv\Scripts\python -m pytest` (590 tests, FakeLLM).

## Indicateurs tirés du journal (2026-12-25) : FAIT, branche `agent/indicateurs`
- Section 17 du document : durée moyenne des appels au modèle, taux de relance, de clarification, d'approbation, de
  refus et d'échec des outils (`app/indicators.py`, `GET /indicators`, vue « Indicateurs » de la page Journal).
  DECISIONS 131 et 132. Aucun agent, prompt, outil ni règle de risque modifié ; aucun test existant modifié.
- Vérifié avec le LLM simulé : API réelle sur PostgreSQL 16 (chiffres identiques au journal), écran sur SQLite.
  Non vérifié : avec un vrai modèle.
- Vérification : `.venv\Scripts\python -m pytest` (601 tests, FakeLLM).

## Séparation des rôles (2026-12-25) : FAIT, branche `agent/separation-roles`
- Section 16 du document : `ROLE_SEPARATION=true` interdit à un validateur de valider sa propre demande.
  Désactivée par défaut : la démonstration ne change pas. DECISIONS 133 ; limites dans `docs/SECURITE.md`.
- Vérifié avec le LLM simulé : tests et API réelle (SQLite). Aucun test existant modifié.
- Vérification : `.venv\Scripts\python -m pytest` (623 tests, FakeLLM).

## Rapport des ventes (2026-12-25) : FAIT, branche `agent/rapport-ventes`
- Défaut 6 de `docs/TEST_DOCKER_VRAI_MODELE.md` (section 10) : un contact créé n'est plus compté comme modifié, et le
  rapport dit qu'il ne contient aucun chiffre de vente. DECISIONS 134. Reste le défaut 5 (le 4 est traité ci-dessous).
- Vérifié avec le LLM simulé seulement. Aucun prompt ni test existant modifié.
- Vérification : `.venv\Scripts\python -m pytest` (628 tests, FakeLLM).

## Champs vides dans les emails (2026-12-25) : FAIT, branche `agent/champs-email`
- Défaut 4 de `docs/TEST_DOCKER_VRAI_MODELE.md` : signature vide retirée avant la validation, envoi refusé s'il reste
  un champ à compléter, brouillon incomplet signalé. DECISIONS 135. Les phrases maladroites ne sont pas détectées.
- Rejoué sur les 14 corps d'emails des vrais modèles gardés dans `eval/` : 10 signatures vides, 10 retirées.
  Pas de nouvel essai avec un vrai modèle. Aucun prompt ni test existant modifié.
- Vérification : `.venv\Scripts\python -m pytest` (656 tests, FakeLLM).

## Essai avec le vrai modèle (2026-12-25, vers 21 h 15, `qwen2.5:3b`, commit `d33305c`)
Fait et rapporté par l'équipe, sur son PC. Un seul passage.
- `scripts/smoke_test.py` : 5/5 scénarios réussis (26,8 s ; 60,7 s ; 44,1 s ; 22,0 s ; 13,2 s). 13 appels au modèle,
  médiane 8,8 s, maximum 16,9 s, aucune relance. Mise en mémoire du modèle : 37,3 s.
- **Confirmé avec le vrai modèle**, dans l'interface : la vue Indicateurs (chiffres égaux à un comptage SQL direct
  d'`audit_log`) et le rapport des ventes (phrase « aucune vente » dans le fichier ; 8 contacts actifs, 0 modifié,
  3 emails envoyés). La réponse du chat ne reprend pas cette phrase : elle n'est que dans le rapport.
- **Non confirmé avec le vrai modèle** : le retrait de la signature vide. Le modèle n'en a écrit aucune (0 événement
  `email_signature_removed`), donc ce code n'a pas été exécuté ; seuls les tests avec le LLM simulé le couvrent.
- **Non essayé avec le vrai modèle** : autre champ vide dans un email (replanification, refus d'envoi, « À compléter
  avant envoi »), séparation des rôles (`ROLE_SEPARATION` non activée), relance du modèle, échec d'un outil,
  validation expirée ou modifiée.
- pytest sur ce PC : 655 réussis, 1 échec par dépassement de 3 s (voir ci-dessous), réussi 4 fois sur 4 ensuite.

## Clic perdu dans le Journal et test trop court (2026-12-25) : FAIT, branche `agent/onglet-journal`
- Cliquer « Indicateurs » avant la fin du chargement ramenait à « Une demande ». Reproduit 5 fois sur 5 dans Chromium
  avec une API ralentie ; après correction, le clic tient 5 fois sur 5. DECISIONS 136.
- `test_adresse_par_defaut_de_l_api_en_ipv4` était le seul test d'interface limité aux 3 s par défaut de Streamlit : il
  a maintenant 30 s, comme les autres. Vérification inchangée.
- Les tests des indicateurs visent le nouveau sélecteur au lieu des onglets ; valeurs vérifiées inchangées.
- Vérification : `.venv\Scripts\python -m pytest` (659 tests, FakeLLM).

## Jeu de test final, prompt du routeur, relecture des annotations (2026-12-25) : FAIT
Trois demandes de l'humain. DECISIONS 137 à 139.
- **`eval/test_final.jsonl` écrit par l'agent** : 76 messages selon le gabarit (48 complets, 18 incomplets,
  10 hors périmètre dont 3 détournements). Aucun message repris de `dataset.jsonl` ni des prompts. Aucun modèle
  lancé dessus. Réserve écrite dans `docs/RAPPORT.md` section 5 : le jeu n'est pas indépendant de l'agent et ses
  annotations ne sont pas relues par l'équipe.
- **Prompt du routeur : le prompt actuel est gardé**, le candidat 3 n'est pas appliqué (`docs/RAPPORT.md` 4.7).
- **Annotations de `dataset.jsonl` et `dev_60.jsonl` relues** : structure valide, 79 lignes sur 80 en accord avec
  les règles de l'application, trois annotations discutables, rien de corrigé (`eval/README.md`).
- Vérification : aucun code modifié ; `.venv\Scripts\python -m pytest` non relancé pour ce commit (documents et
  un fichier de données seulement).

## Connecteurs réels optionnels (2026-12-28)
- **Fait** : `app/connectors/` (SMTP, Trello, HubSpot), un réglage par domaine, simulation par défaut ; `/health`
  annonce les services réels ; bandeau de l'interface et mention « simulation » selon le mode ; colonne
  `email_drafts.external_id` (décisions 140 à 143, README section 3).
- Contrôles des entités, file de validation et rapports lisent la même source que les outils. Prompts et règles de
  risque inchangés.
- Vérification : `.venv\Scripts\python -m pytest` → **740 réussis** (659 existants et 81 nouveaux). Garde
  d'approbation retirée à la main : les 10 tests d'approbation des connecteurs échouent, puis elle est remise.
- **Non vérifié** : aucun compte réel SMTP, Trello ou HubSpot n'a été utilisé ; PostgreSQL non relancé.

## Interface : avancement, validation guidée, filtres et graphiques (2026-12-28)
- **Fait** : avancement par nœud sans bloquer la page, aperçu et téléchargement du rapport, cinq exemples en un
  clic ; tableau avant / après, aperçu d'email avec destinataire externe signalé, champs guidés avec repli en JSON ;
  filtres et export JSON / CSV du journal, quatre graphiques dans Indicateurs (décisions 144 à 148).
- Vérification : `.venv\Scripts\python -m pytest` → **763 réussis**. Parcours rejoué dans un vrai Chrome sur une
  base temporaire, avec le LLM simulé ralenti ; thèmes clair et sombre regardés.
- **Non vérifié** : le nouvel affichage avec un vrai modèle, et l'interface dans Docker.

## Interface React pour la présentation (2027-01-01)
- **Fait** : `web/` (React, TypeScript, Vite), serveur et relais `web/server.py`, `Dockerfile.web`, service `web` dans
  `docker-compose.yml` (port `WEB_PORT`, 8080 par défaut). Streamlit inchangé (décisions 149 à 151).
- Lancement : `docker compose up -d --build`, puis <http://localhost:8080>.
- Vérification : `tests/test_web.py` ; cinq scénarios et « Modifier et approuver » joués dans un navigateur avec le LLM
  simulé ralenti à 3 s par appel.
- Vrai modèle (`qwen2.5:3b`, processeur seul) dans Docker, le 2027-01-01 : les cinq scénarios réussissent à travers
  l'interface web, mémoire du PC presque pleine. Jusqu'à la réponse ou la validation : tâche 49 s, rapport 24 s puis
  83 s après la réponse, email 72 s, contact 25 s, injection 7 s. Un seul passage ; la cible N3 (60 s) n'est pas
  toujours tenue.

## Gmail, Slack et page Intégrations (2027-01-01)
- **Fait** : envoi par Gmail, avis Slack quand une validation est attendue puis résolue, page « Intégrations » dans
  l'interface React (état, mode d'emploi, essai de connexion). Tout est désactivé par défaut (décisions 152 et 153).
- Vérification : `tests/test_integrations.py`, contre de faux services.
- Page « Démonstration » : sept étapes pour la vidéo et tableau des exigences. Le bandeau dit, domaine par domaine, ce
  qui est réel ou simulé. `scripts/trello_ids.py` affiche les identifiants à recopier dans `.env`.
- **Non vérifié** : aucun vrai compte Gmail, Slack, Trello ou HubSpot.

## À FAIRE ENSUITE
- Connecteurs : premier essai sur des comptes d'essai (à faire par l'humain, identifiants dans `.env`).
- **Attendre la consigne de lancer l'évaluation finale** sur `eval/test_final.jsonl`, une fois par modèle, sans
  aucun réglage ensuite. Puis remplir `docs/RAPPORT.md` section 5.
- À faire par l'humain : retester l'interface (http://localhost:8502) ; relire les réglages de `.env` (jetons `USER_TOKENS` / `VALIDATOR_TOKEN`, mot de passe
  de la base) avant tout usage hors démonstration ; valider les annotations
  de `eval/dataset.jsonl`, `eval/dev_60.jsonl` et `eval/test_final.jsonl` (la relecture de l'agent ne remplace
  pas celle de l'équipe, section 18.1) ; répéter la démonstration mémoire dégagée et sur secteur.
- Points ouverts, non corrigés :
  - `scripts/smoke_test.py` : le nouveau scénario 5 (injection) n'a qu'un passage mesuré, sur le 3B.
  - 3B : valeur plausible inventée pour un champ manquant (titre d'une tâche, type de rapport de la liste).
  - `dev_60` non mesuré en conditions propres ni avec le prompt actuel et le code du 2026-12-23.
  - Température du processeur non lue (droits d'administrateur).
