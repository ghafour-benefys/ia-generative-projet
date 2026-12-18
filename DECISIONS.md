# DECISIONS — choix faits sans l'humain

| # | Décision | Raison |
|---|---|---|
| 1 | Python 3.13 pour l'environnement virtuel (3.15 est le défaut de la machine). | Meilleure compatibilité des dépendances ; le document demande 3.11+. |
| 2 | Versions installées : langgraph 1.3.5, langgraph-checkpoint-sqlite 3.2.0, ollama 0.6.5, pydantic 2.14.4, fastapi 0.168.3. API vérifiées par introspection : `langgraph.types.interrupt(value)`, `Command(resume=...)`, `SqliteSaver(conn)`, `PostgresSaver(conn)`, `ollama.Client.chat(format=<schéma JSON>)`. | Le document demande de vérifier les noms réels. |
| 3 | Les objets Pydantic `Intent`/`Plan` restent dans l'état du graphe ; le checkpointer reçoit une liste d'autorisation msgpack pour `app.schemas`. | LangGraph 1.3 avertit que les types non enregistrés seront bloqués à la désérialisation. |
| 4 | `call_structured` : 1 appel initial + `max_retries` (2) relances ; `LLMOutputError` quand les 2 relances échouent aussi. | Sections 6.1 (« après max_retries échecs ») et 15 (« 2 relances ») sont ambiguës ; on retient « 2 relances » qui est explicite. |
| 5 | Le `FakeLLM` vit dans `app/fake_llm.py` (fichier hors arborescence) : réponses scriptées fixes, sinon règles déterministes par mots-clés. | Garde `llm.py` court ; les règles permettent `run_eval.py` et la démo sans Ollama. |
| 6 | Rapports en Markdown seul (pas de WeasyPrint). Alembic non configuré : tables créées par `create_all` au démarrage. | Le document autorise « Markdown seul » ; l'arborescence ne contient pas de dossier de migrations. |
