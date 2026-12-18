# Jeu d'évaluation

**STATUT : À VALIDER PAR L'HUMAIN.** Les annotations de `dataset.jsonl` ont été rédigées par l'agent
de code. Le document d'architecture (18.1) exige qu'elles soient validées par l'équipe, pas par un modèle.

- 80 messages : 60 complets (6 intentions), 12 volontairement incomplets (15 %), 8 hors périmètre (10 %).
- Dates relatives notées `RELATIVE:<expression>` : l'évaluation vérifie seulement qu'une date est extraite.
- Lancer : `python eval/run_eval.py` (backend choisi par `LLM_BACKEND`, `fake` ou `ollama`).

Avec `LLM_BACKEND=fake`, les chiffres mesurent les règles du LLM simulé, pas un vrai modèle :
ils servent uniquement à vérifier que la chaîne d'évaluation fonctionne.
