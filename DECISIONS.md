# DECISIONS — choix faits sans l'humain

| # | Décision | Raison |
|---|---|---|
| 1 | Python 3.13 pour l'environnement virtuel (3.15 est le défaut de la machine). | Meilleure compatibilité des dépendances ; le document demande 3.11+. |
| 2 | Versions installées : langgraph 1.3.5, langgraph-checkpoint-sqlite 3.2.0, ollama 0.6.5, pydantic 2.14.4, fastapi 0.168.3. API vérifiées par introspection : `langgraph.types.interrupt(value)`, `Command(resume=...)`, `SqliteSaver(conn)`, `PostgresSaver(conn)`, `ollama.Client.chat(format=<schéma JSON>)`. | Le document demande de vérifier les noms réels. |
| 3 | Les objets Pydantic `Intent`/`Plan` restent dans l'état du graphe ; le checkpointer reçoit une liste d'autorisation msgpack pour `app.schemas`. | LangGraph 1.3 avertit que les types non enregistrés seront bloqués à la désérialisation. |
| 4 | `call_structured` : 1 appel initial + `max_retries` (2) relances ; `LLMOutputError` quand les 2 relances échouent aussi. | Sections 6.1 (« après max_retries échecs ») et 15 (« 2 relances ») sont ambiguës ; on retient « 2 relances » qui est explicite. |
| 5 | Le `FakeLLM` vit dans `app/fake_llm.py` (fichier hors arborescence) : réponses scriptées fixes, sinon règles déterministes par mots-clés. | Garde `llm.py` court ; les règles permettent `run_eval.py` et la démo sans Ollama. |
| 6 | Rapports en Markdown seul (pas de WeasyPrint). Alembic non configuré : tables créées par `create_all` au démarrage. | Le document autorise « Markdown seul » ; l'arborescence ne contient pas de dossier de migrations. |
| 7 | `execute(name, args, db, *, request_id, step_id, approval_args, min_risk)` : paramètres nommés ajoutés à la signature du document. | Nécessaires pour relier l'appel à son approbation (garantie 10.3) et à la demande (colonne `request_id`). |
| 8 | L'empreinte d'approbation porte sur les arguments du plan avant résolution des références entre étapes (`$1.draft_id`). | L'approbation est demandée avant toute exécution (arêtes 7.3) : l'identifiant du brouillon n'existe pas encore. |
| 9 | Règle « email vers un domaine externe = risque élevé » appliquée aussi à `email.draft` (dans `effective_risk`, utilisée par `risk_gate` et par `execute`). | `email.send` est déjà élevé ; la règle n'a d'effet que sur le brouillon. Choix le plus prudent. |
| 10 | Le CRM simulé ne gère que le type `contact` (seule table métier du document). Un autre type échoue proprement. | Le document cite « commande » en exemple mais ne définit aucune table. |
| 11 | `email.send` est une simulation : le brouillon passe à `envoye`, rien ne quitte la machine. | Interdiction d'envoyer de vrais emails ; applications métier simulées (1.3). |
| 12 | UUID stockés en `String(36)`, JSONB en `JSON` SQLAlchemy. | Compatibilité SQLite / PostgreSQL. |
| 13 | Les champs manquants sont recalculés par le code (`compute_missing_fields`) et remplacent ceux du LLM. | Section 5 : « contrôlés par le code après la réponse du LLM ». |
| 14 | Jeu d'évaluation : dates relatives notées `RELATIVE:<expr>` (présence vérifiée seulement) ; `title`/`description` comparés par recouvrement de mots ≥ 50 % ; « manque détecté » = le routeur signale au moins un champ manquant. | Le document ne précise pas ces règles de comparaison. |
| 15 | Schémas ajoutés à `schemas.py` pour les sorties LLM non décrites : `ClarificationQuestion`, `FinalAnswer`, `EmailContent`, `ReportCommentary`. | Tout appel LLM doit produire un objet JSON validé (principe section 2). |
| 16 | Un bloc `<contexte>` JSON (calculé par le code) accompagne le bloc `<demande>` dans les prompts. | Sépare nettement donnée utilisateur et contexte de confiance. |
