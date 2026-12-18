# PROGRESS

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
