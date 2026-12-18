# PROGRESS

## Étape 0 — mise en place : FAIT
- docs/ARCHITECTURE.md déplacé, branche `agent/build`, venv Python 3.13, dépendances installées, API vérifiées.

## Étape 1 — Socle : FAIT (34 tests verts)
Plan : arborescence, `config.py`, `schemas.py`, `llm.py` (appel structuré + relance, client Ollama), `fake_llm.py`, tests schémas + llm.
Vérification : `.venv/Scripts/python -m pytest tests/test_schemas.py tests/test_llm.py`
