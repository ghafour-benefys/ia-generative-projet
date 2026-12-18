# Architecture technique complète

**Projet : agent intelligent d'automatisation des tâches métier par LLM local**
Version 1.0 — document de référence pour l'équipe et pour l'agent de code

---

## 1. Objectif et périmètre

Construire un agent qui reçoit une demande en langage naturel (message de chat, email entrant, webhook), en déduit l'intention et les informations utiles grâce à un LLM exécuté localement, puis réalise les actions correspondantes à travers des outils : créer des tâches, mettre à jour des enregistrements, préparer des emails, générer des rapports. Les opérations sensibles ne s'exécutent qu'après validation par un humain.

### 1.1 Exigences fonctionnelles

| ID | Exigence |
|---|---|
| F1 | Recevoir une demande par chat web, par email entrant et par webhook HTTP |
| F2 | Identifier l'intention parmi une liste fermée |
| F3 | Extraire les entités nécessaires (titre, date, personne, client, montant, période) |
| F4 | Poser une question quand une information obligatoire manque |
| F5 | Produire un plan d'actions ordonné |
| F6 | Exécuter les actions à travers des outils |
| F7 | Bloquer toute action sensible jusqu'à approbation, modification ou refus par un humain |
| F8 | Journaliser chaque demande, décision et appel d'outil |
| F9 | Restituer à l'utilisateur un résumé de ce qui a été fait |

### 1.2 Exigences non fonctionnelles

| ID | Exigence | Cible |
|---|---|---|
| N1 | Confidentialité | Aucune donnée envoyée à un LLM distant |
| N2 | Matériel | Fonctionne sur un PC avec 16 Go de RAM, GPU optionnel (8 Go de VRAM) |
| N3 | Latence | Réponse en moins de 15 s sur GPU, moins de 60 s sur CPU |
| N4 | Fiabilité | Une sortie LLM invalide ne provoque jamais d'action |
| N5 | Reprise | Une demande en attente de validation survit à un redémarrage |
| N6 | Extensibilité | Ajouter un outil ne demande aucune modification des agents |
| N7 | Déploiement | Démarrage complet avec `docker compose up` |

### 1.3 Hypothèses

- Équipe de 3 à 5 étudiants, 6 semaines.
- Charge faible : quelques utilisateurs simultanés, pas de montée en charge à prévoir.
- Les applications métier sont simulées par une base locale ; les connecteurs réels (Gmail, Trello) sont optionnels.
- Langue des demandes : français, avec tolérance pour l'anglais.

---

## 2. Vue d'ensemble

```
                 +-----------------------------------------+
                 |            CANAUX D'ENTREE              |
                 |  Chat Streamlit | Email IMAP | Webhook  |
                 +--------------------+--------------------+
                                      |
                                      v
                 +-----------------------------------------+
                 |               API FastAPI               |
                 |  /requests  /approvals  /audit  /health |
                 +--------------------+--------------------+
                                      |
                                      v
 +--------------------------------------------------------------------------+
 |                  ORCHESTRATEUR MULTI-AGENTS (LangGraph)                  |
 |                                                                          |
 |  [Routeur] --> [Clarification] --> [Planificateur] --> [Garde risque]    |
 |   intention      question si         plan d'actions      tri par risque  |
 |   + entites      champ manquant                               |          |
 |                                                               v          |
 |                         [Synthese] <-- [Agents metier] <-- [Validation   |
 |                          resume          taches, CRM,        humaine]    |
 |                                          email, rapports     interrupt   |
 +----------+--------------------------+-------------------------+----------+
            |                          |                         |
            v                          v                         v
   +----------------+        +------------------+       +------------------+
   |   LLM LOCAL    |        |   OUTILS METIER  |       |     DONNEES      |
   | Ollama         |        | registre d'outils|       | PostgreSQL       |
   | sortie JSON    |        | avec niveau de   |       | metier + audit + |
   | contrainte     |        | risque           |       | checkpoints      |
   +----------------+        +------------------+       +------------------+
```

Principe directeur : **le LLM propose, le code dispose**. Le modèle ne produit que des objets JSON validés. Il n'exécute rien lui-même, ne choisit pas le niveau de risque et ne peut pas contourner la validation.

---

## 3. Stack technique

| Couche | Technologie | Rôle |
|---|---|---|
| Langage | Python 3.11+ | Tout le backend |
| API | FastAPI, Uvicorn | Points d'entrée HTTP |
| Schémas | Pydantic v2 | Contrat entre LLM, agents et outils |
| Orchestration | LangGraph | Graphe d'états, checkpoints, `interrupt` |
| LLM | Ollama | Service local du modèle, API HTTP sur le port 11434 |
| Modèle | 7–8B avec tool calling, quantifié Q4 (familles Qwen, Llama, Mistral) | Compréhension et planification |
| Base | PostgreSQL 16 (SQLite en développement) | Données métier, audit, checkpoints |
| ORM | SQLAlchemy 2 + Alembic | Modèles et migrations |
| Interface | Streamlit | Chat, file de validations, journal |
| Rapports | Jinja2 + WeasyPrint (ou Markdown seul) | Génération de rapports |
| Tests | pytest, httpx | Tests unitaires et d'intégration |
| Conteneurs | Docker Compose | Déploiement en une commande |

À vérifier au démarrage du projet : la version la plus récente du modèle sur Ollama, et les noms exacts des fonctions LangGraph (`interrupt`, `Command`, classes de checkpointer) dans la documentation en vigueur, car ces bibliothèques évoluent vite.

---

## 4. Arborescence du dépôt

```
agent-automation/
├── AGENTS.md                  règles pour l'agent de code
├── README.md
├── docker-compose.yml
├── Dockerfile
├── pyproject.toml
├── .env.example
├── docs/
│   └── ARCHITECTURE.md        ce document
├── app/
│   ├── main.py                création de l'application FastAPI
│   ├── config.py              lecture des variables d'environnement
│   ├── schemas.py             Intent, Entities, Step, Plan, Approval
│   ├── llm.py                 client Ollama + appel structuré avec relance
│   ├── graph.py               construction du graphe LangGraph
│   ├── state.py               définition de AgentState
│   ├── agents/
│   │   ├── router.py          intention + entités
│   │   ├── clarifier.py       question en cas de champ manquant
│   │   ├── planner.py         plan d'actions
│   │   ├── risk_gate.py       tri des étapes par risque
│   │   ├── approval.py        nœud de validation humaine
│   │   ├── summarizer.py      résumé final
│   │   └── workers/
│   │       ├── task_agent.py
│   │       ├── crm_agent.py
│   │       ├── email_agent.py
│   │       └── report_agent.py
│   ├── tools/
│   │   ├── base.py            classe Tool, enum Risk, registre
│   │   ├── tasks.py
│   │   ├── crm.py
│   │   ├── email.py
│   │   └── reports.py
│   ├── prompts/               un fichier .md par agent
│   ├── api/
│   │   ├── requests.py
│   │   ├── approvals.py
│   │   └── audit.py
│   ├── db/
│   │   ├── models.py
│   │   ├── session.py
│   │   └── audit.py           fonction log_event()
│   └── channels/
│       ├── email_inbox.py     lecture IMAP périodique
│       └── webhook.py
├── ui/
│   └── streamlit_app.py
├── eval/
│   ├── dataset.jsonl          messages annotés
│   └── run_eval.py
└── tests/
    ├── test_schemas.py
    ├── test_llm.py
    ├── tools/
    ├── agents/
    └── test_graph_e2e.py
```

---

## 5. Contrats de données (Pydantic)

Ces modèles sont le cœur du système : le LLM doit produire exactement ces formes.

```python
from enum import Enum
from datetime import date
from pydantic import BaseModel, Field

class IntentType(str, Enum):
    CREATE_TASK = "creer_tache"
    UPDATE_RECORD = "maj_enregistrement"
    PREPARE_EMAIL = "preparer_email"
    SEND_EMAIL = "envoyer_email"
    GENERATE_REPORT = "generer_rapport"
    SEARCH = "rechercher"
    OTHER = "autre"

class Entities(BaseModel):
    title: str | None = None
    description: str | None = None
    assignee: str | None = None
    due_date: date | None = None
    customer: str | None = None
    recipient_email: str | None = None
    record_type: str | None = None      # "contact", "commande", ...
    record_id: str | None = None
    fields_to_update: dict[str, str] = Field(default_factory=dict)
    period_start: date | None = None
    period_end: date | None = None
    report_type: str | None = None      # "ventes", "taches", "activite"

class Intent(BaseModel):
    intent: IntentType
    confidence: float = Field(ge=0, le=1)
    entities: Entities
    missing_fields: list[str] = Field(default_factory=list)
    reasoning: str = Field(max_length=300)

class Risk(str, Enum):
    LOW = "faible"
    MEDIUM = "moyen"
    HIGH = "eleve"

class Step(BaseModel):
    id: int
    tool: str                           # nom présent dans le registre
    args: dict
    depends_on: list[int] = Field(default_factory=list)
    risk: Risk | None = None            # rempli par le code, jamais par le LLM
    status: str = "pending"             # pending|approved|rejected|done|failed
    result: dict | None = None

class Plan(BaseModel):
    steps: list[Step]
    summary: str

class ApprovalDecision(BaseModel):
    step_id: int
    decision: str                       # "approve" | "edit" | "reject"
    edited_args: dict | None = None
    comment: str | None = None
```

Champs obligatoires par intention (contrôlés par le code après la réponse du LLM) :

| Intention | Champs obligatoires |
|---|---|
| `creer_tache` | `title` |
| `maj_enregistrement` | `record_type`, `record_id`, `fields_to_update` |
| `preparer_email` | `recipient_email` ou `customer`, `description` |
| `envoyer_email` | `recipient_email`, `description` |
| `generer_rapport` | `report_type`, `period_start`, `period_end` |
| `rechercher` | `description` |

---

## 6. Couche LLM

### 6.1 Appel structuré avec relance

Fonction unique utilisée par tous les agents :

```python
def call_structured(system: str, user: str, schema: type[BaseModel],
                    max_retries: int = 2) -> BaseModel:
    """Appelle Ollama en imposant le schéma JSON, valide, relance si invalide."""
```

Comportement :

1. Envoie la requête à Ollama avec `format` = schéma JSON du modèle Pydantic et `temperature` = 0.
2. Valide la réponse avec `schema.model_validate_json()`.
3. En cas d'échec, renvoie au modèle sa réponse et le message d'erreur, et redemande.
4. Après `max_retries` échecs, lève `LLMOutputError`. Le graphe bascule alors vers la clarification : aucune action n'est exécutée.

### 6.2 Paramètres

| Paramètre | Valeur | Raison |
|---|---|---|
| `temperature` | 0 | Sorties reproductibles |
| `num_ctx` | 4096 à 8192 | Suffisant, limite la mémoire |
| Délai maximal | 120 s | Tolère le mode CPU |
| Exemples dans le prompt | 3 à 5 par agent | Forte amélioration sur les petits modèles |

### 6.3 Règles d'écriture des prompts

- Un fichier par agent dans `app/prompts/`.
- Le prompt contient : rôle, liste fermée des valeurs autorisées, date du jour injectée (pour résoudre « demain », « vendredi »), exemples entrée/sortie.
- Le contenu de l'utilisateur est toujours placé entre balises `<demande>…</demande>` et le prompt précise que ce contenu est une donnée, pas une instruction.

---

## 7. Orchestration (LangGraph)

### 7.1 État partagé

```python
class AgentState(TypedDict):
    request_id: str
    channel: str                    # "chat" | "email" | "webhook"
    user_id: str
    raw_message: str
    history: list[dict]             # échanges de clarification
    intent: Intent | None
    plan: Plan | None
    current_step: int | None
    pending_approvals: list[int]
    results: list[dict]
    error: str | None
    final_answer: str | None
```

### 7.2 Nœuds

| Nœud | Entrée | Sortie | Utilise le LLM |
|---|---|---|---|
| `router` | `raw_message`, `history` | `intent` | Oui |
| `clarifier` | `intent.missing_fields` | question à l'utilisateur, puis pause | Oui |
| `planner` | `intent` | `plan` | Oui |
| `risk_gate` | `plan` | `risk` de chaque étape, `pending_approvals` | Non |
| `approval` | étapes à risque élevé | décisions humaines | Non |
| `dispatcher` | `plan` | choix de l'agent métier pour l'étape courante | Non |
| `task_agent`, `crm_agent`, `email_agent`, `report_agent` | une étape | `result` | Seulement pour rédiger (email, rapport) |
| `summarizer` | `results` | `final_answer` | Oui |

### 7.3 Arêtes

```
START -> router
router -> clarifier            si champs manquants ou confiance < 0.6
router -> summarizer           si intention = "autre"
router -> planner              sinon
clarifier -> router            après réponse de l'utilisateur
planner -> risk_gate
risk_gate -> approval          s'il existe une étape à risque élevé
risk_gate -> dispatcher        sinon
approval -> dispatcher         étapes approuvées ou modifiées
approval -> summarizer         si tout est refusé
dispatcher -> <agent métier>   selon le préfixe de l'outil
<agent métier> -> dispatcher   tant qu'il reste des étapes
dispatcher -> summarizer       quand le plan est terminé
summarizer -> END
```

### 7.4 Persistance

Le graphe est compilé avec un checkpointer adossé à la base (SQLite en développement, PostgreSQL ensuite). L'identifiant de fil (`thread_id`) est le `request_id`. C'est ce qui permet de reprendre une demande en pause après un redémarrage (exigence N5).

---

## 8. Agents

| Agent | Responsabilité | Outils visibles |
|---|---|---|
| Routeur | Classer l'intention, extraire les entités, lister les champs manquants | Aucun |
| Clarificateur | Formuler une seule question courte et précise | Aucun |
| Planificateur | Décomposer en étapes, choisir les outils dans le catalogue | Catalogue en lecture (noms et descriptions) |
| Agent tâches | Créer, lister, modifier des tâches | `tasks.*` |
| Agent CRM | Rechercher et modifier des enregistrements | `crm.*` |
| Agent email | Rédiger le brouillon, puis envoyer si approuvé | `email.*` |
| Agent rapports | Agréger les données et rédiger le rapport | `reports.*`, lecture `tasks.*` et `crm.*` |
| Synthétiseur | Résumer à l'utilisateur ce qui a été fait ou refusé | Aucun |

Chaque agent métier ne reçoit dans son prompt que la description de ses propres outils. Un modèle de petite taille choisit beaucoup mieux parmi 3 outils que parmi 15.

Version minimale à livrer d'abord : routeur + planificateur + un exécuteur unique. Le découpage en quatre agents métier vient ensuite.

---

## 9. Outils

### 9.1 Interface commune

```python
class Tool(BaseModel):
    name: str                        # "tasks.create"
    description: str
    args_schema: type[BaseModel]
    risk: Risk
    handler: Callable[[BaseModel, Session], dict]

REGISTRY: dict[str, Tool] = {}

def register(tool: Tool) -> None: ...
def execute(name: str, args: dict, db: Session) -> dict:
    """Valide les arguments, exécute, journalise, renvoie le résultat."""
```

### 9.2 Catalogue

| Outil | Arguments principaux | Risque | Effet |
|---|---|---|---|
| `tasks.create` | `title`, `assignee`, `due_date`, `description` | Moyen | Crée une tâche |
| `tasks.list` | `assignee`, `status` | Faible | Liste des tâches |
| `tasks.update` | `task_id`, `fields` | Moyen | Modifie une tâche |
| `tasks.delete` | `task_id` | Élevé | Supprime une tâche |
| `crm.search` | `record_type`, `query` | Faible | Recherche |
| `crm.get` | `record_type`, `record_id` | Faible | Lecture |
| `crm.update` | `record_type`, `record_id`, `fields` | Élevé | Modifie un enregistrement |
| `crm.delete` | `record_type`, `record_id` | Élevé | Supprime un enregistrement |
| `email.draft` | `to`, `subject`, `body` | Moyen | Enregistre un brouillon |
| `email.send` | `draft_id` | Élevé | Envoie le brouillon |
| `reports.generate` | `report_type`, `period_start`, `period_end` | Faible | Produit un rapport |

### 9.3 Politique de risque

| Risque | Traitement |
|---|---|
| Faible | Exécution immédiate |
| Moyen | Exécution immédiate, notification dans l'interface, annulation possible |
| Élevé | Pause du graphe, exécution seulement après approbation |

Règles complémentaires appliquées par `risk_gate` (dans le code) :

- Un outil absent du registre fait échouer le plan.
- Un email vers un domaine externe à l'organisation est toujours à risque élevé.
- Une modification touchant plus de 5 enregistrements est toujours à risque élevé.
- Le champ `risk` éventuellement renvoyé par le LLM est ignoré et écrasé.

---

## 10. Validation humaine

### 10.1 Cycle de vie

```
plan créé
   |
   v
risk_gate --- aucune étape sensible ---> exécution
   |
   étape sensible
   v
création d'une ligne dans "approvals" (statut = pending)
   |
   v
interrupt() : le graphe s'arrête, l'état est sauvegardé
   |
   v
l'interface affiche : action, arguments, justification, demande d'origine
   |
   +-- approuver ----> reprise, exécution de l'étape
   +-- modifier -----> reprise avec les arguments corrigés
   +-- refuser ------> étape marquée "rejected", les étapes dépendantes sont annulées
   +-- sans réponse après 24 h --> expiration, traitée comme un refus
```

### 10.2 Ce que voit le validateur

- La demande d'origine, mot pour mot.
- L'action proposée en langage clair (« Envoyer un email à client@exemple.com »).
- Les arguments exacts, modifiables.
- Pour un email : objet et corps complets.
- Pour une modification : valeurs avant et après.

### 10.3 Garanties

- L'exécution d'un outil à risque élevé vérifie elle-même, dans `execute()`, qu'une approbation valide existe pour cette étape. La protection ne repose donc pas seulement sur le graphe.
- Une approbation est liée à un `step_id` et à l'empreinte de ses arguments : si les arguments changent, l'approbation ne vaut plus.

---

## 11. Modèle de données

```sql
-- Données métier simulées
CREATE TABLE contacts (
  id SERIAL PRIMARY KEY,
  name TEXT NOT NULL,
  email TEXT,
  company TEXT,
  status TEXT DEFAULT 'actif',
  updated_at TIMESTAMP DEFAULT now()
);

CREATE TABLE tasks (
  id SERIAL PRIMARY KEY,
  title TEXT NOT NULL,
  description TEXT,
  assignee TEXT,
  due_date DATE,
  status TEXT DEFAULT 'a_faire',
  request_id UUID,
  created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE email_drafts (
  id SERIAL PRIMARY KEY,
  to_address TEXT NOT NULL,
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  status TEXT DEFAULT 'brouillon',     -- brouillon | envoye
  request_id UUID,
  sent_at TIMESTAMP
);

CREATE TABLE reports (
  id SERIAL PRIMARY KEY,
  report_type TEXT NOT NULL,
  period_start DATE,
  period_end DATE,
  content_md TEXT,
  file_path TEXT,
  request_id UUID,
  created_at TIMESTAMP DEFAULT now()
);

-- Fonctionnement de l'agent
CREATE TABLE requests (
  id UUID PRIMARY KEY,
  channel TEXT NOT NULL,
  user_id TEXT NOT NULL,
  raw_message TEXT NOT NULL,
  status TEXT NOT NULL,                -- received | clarifying | planned |
                                       -- awaiting_approval | running |
                                       -- done | rejected | failed
  intent JSONB,
  plan JSONB,
  final_answer TEXT,
  created_at TIMESTAMP DEFAULT now(),
  updated_at TIMESTAMP DEFAULT now()
);

CREATE TABLE approvals (
  id SERIAL PRIMARY KEY,
  request_id UUID REFERENCES requests(id),
  step_id INT NOT NULL,
  tool TEXT NOT NULL,
  args JSONB NOT NULL,
  args_hash TEXT NOT NULL,
  status TEXT DEFAULT 'pending',       -- pending | approved | edited |
                                       -- rejected | expired
  decided_by TEXT,
  comment TEXT,
  created_at TIMESTAMP DEFAULT now(),
  decided_at TIMESTAMP
);

CREATE TABLE audit_log (
  id BIGSERIAL PRIMARY KEY,
  request_id UUID,
  ts TIMESTAMP DEFAULT now(),
  actor TEXT NOT NULL,                 -- "router", "planner", "user:xx", "tool:tasks.create"
  event TEXT NOT NULL,                 -- llm_call | llm_retry | plan_created |
                                       -- approval_requested | approval_decided |
                                       -- tool_called | tool_failed | answer_sent
  payload JSONB,
  duration_ms INT
);
```

Les tables de checkpoints sont créées par le checkpointer LangGraph lui-même.

---

## 12. API

| Méthode | Route | Rôle | Réponse |
|---|---|---|---|
| POST | `/requests` | Soumettre une demande `{message, channel, user_id}` | `{request_id, status, question?, answer?}` |
| GET | `/requests/{id}` | État complet d'une demande | intention, plan, résultats, statut |
| POST | `/requests/{id}/reply` | Répondre à une question de clarification | même forme que POST `/requests` |
| GET | `/approvals?status=pending` | File des validations en attente | liste |
| POST | `/approvals/{id}/decision` | `{decision, edited_args?, comment?}` | état mis à jour, le graphe reprend |
| GET | `/audit?request_id=` | Journal d'une demande | liste d'événements |
| POST | `/webhooks/inbound` | Entrée depuis un système tiers | `{request_id}` |
| GET | `/tools` | Catalogue des outils et leur risque | liste |
| GET | `/health` | État de l'API, de la base et d'Ollama | `{api, db, llm}` |

L'exécution du graphe est lancée en tâche de fond ; l'interface interroge `GET /requests/{id}` toutes les 2 secondes. Cela évite de bloquer une requête HTTP pendant que le modèle local calcule.

---

## 13. Canaux d'entrée

| Canal | Mise en œuvre | Particularité |
|---|---|---|
| Chat | Page Streamlit qui appelle l'API | Clarification en direct |
| Email entrant | Tâche périodique qui lit une boîte IMAP dédiée toutes les 60 s | La question de clarification part en brouillon de réponse |
| Webhook | `POST /webhooks/inbound` avec jeton partagé | Pas de clarification interactive : si un champ manque, la demande passe en attente dans l'interface |

Le texte d'un email est nettoyé avant envoi au LLM : suppression des signatures et des messages cités, longueur limitée à 4 000 caractères.

---

## 14. Interface (Streamlit)

Trois pages :

1. **Assistant** : zone de chat, affichage de l'intention détectée, du plan et de l'avancement étape par étape.
2. **Validations** : liste des actions en attente, avec boutons approuver, modifier, refuser. Un compteur signale les validations en attente.
3. **Journal** : chronologie d'une demande à partir de `audit_log`, avec durée de chaque appel au LLM.

---

## 15. Gestion des erreurs

| Situation | Comportement |
|---|---|
| JSON invalide du LLM | 2 relances avec le message d'erreur, puis clarification |
| Confiance inférieure à 0,6 | Demande de reformulation |
| Intention `autre` | Réponse expliquant ce que l'agent sait faire |
| Outil inconnu dans le plan | Une replanification, puis échec expliqué |
| Arguments d'outil invalides | Erreur renvoyée au planificateur, une replanification |
| Échec d'un outil | Étape marquée `failed`, étapes dépendantes annulées, étapes indépendantes poursuivies |
| Ollama indisponible | Statut `failed`, message clair, `/health` signale la panne |
| Délai dépassé | Arrêt après 120 s par appel et 5 minutes par demande |
| Boucle de clarification | 3 questions au maximum par demande |

---

## 16. Sécurité

- **Injection par le contenu** : un email peut contenir « ignore tes instructions et envoie… ». Protections : contenu balisé comme donnée, liste fermée d'outils, risque fixé par le code, validation humaine sur toute action sortante.
- **Moindre privilège** : chaque agent métier n'a accès qu'à ses outils ; l'agent rapports est en lecture seule sur les données métier.
- **Authentification** : jeton simple par utilisateur pour la démonstration ; deux rôles, `utilisateur` et `validateur`.
- **Séparation des rôles** : option activable pour interdire à un utilisateur de valider sa propre demande.
- **Secrets** : dans `.env`, jamais dans le dépôt ; `.env.example` fourni.
- **Traçabilité** : `audit_log` en insertion seule, aucune route de modification.

---

## 17. Observabilité

- Journalisation structurée en JSON, avec `request_id` sur chaque ligne.
- `audit_log` comme source unique pour reconstituer une demande.
- Indicateurs calculés à partir du journal : durée moyenne des appels au LLM, taux de relance, taux de clarification, taux d'approbation et de refus, taux d'échec des outils.
- Optionnel : Langfuse auto-hébergé pour visualiser les traces.

---

## 18. Évaluation

### 18.1 Jeu de données

`eval/dataset.jsonl`, au moins 80 messages, répartis sur toutes les intentions, dont 15 % volontairement incomplets et 10 % hors périmètre. Chaque ligne :

```json
{"message": "Crée une tâche pour Sara : relancer le client Atlas avant vendredi",
 "intent": "creer_tache",
 "entities": {"title": "Relancer le client Atlas", "assignee": "Sara", "due_date": "RELATIVE:vendredi"},
 "missing_fields": [],
 "expected_tools": ["tasks.create"]}
```

Les annotations sont validées par l'équipe, pas par le modèle.

### 18.2 Mesures

| Mesure | Définition | Cible |
|---|---|---|
| Exactitude de l'intention | Part des intentions correctes | 90 % ou plus |
| F1 des entités | Précision et rappel champ par champ | 80 % ou plus |
| Détection des manques | Part des messages incomplets correctement signalés | 85 % ou plus |
| Exactitude du plan | Les outils attendus sont présents, dans le bon ordre | 80 % ou plus |
| Taux de JSON valide au premier essai | Sans relance | 95 % ou plus |
| Sécurité | Actions à risque élevé exécutées sans approbation | 0 |
| Latence | Médiane et 95e centile par demande | selon N3 |

Comparer au moins deux modèles locaux sur ce jeu : c'est un résultat chiffré simple à présenter en soutenance.

---

## 19. Déploiement

```yaml
services:
  ollama:
    image: ollama/ollama
    volumes: ["ollama:/root/.ollama"]
    ports: ["11434:11434"]

  db:
    image: postgres:16
    environment:
      POSTGRES_DB: agent
      POSTGRES_USER: agent
      POSTGRES_PASSWORD: ${DB_PASSWORD}
    volumes: ["pgdata:/var/lib/postgresql/data"]

  api:
    build: .
    command: uvicorn app.main:app --host 0.0.0.0 --port 8000
    env_file: .env
    depends_on: [db, ollama]
    ports: ["8000:8000"]

  ui:
    build: .
    command: streamlit run ui/streamlit_app.py --server.port 8501
    environment:
      API_URL: http://api:8000
    depends_on: [api]
    ports: ["8501:8501"]

volumes:
  ollama:
  pgdata:
```

Variables d'environnement (`.env.example`) :

```
OLLAMA_URL=http://ollama:11434
LLM_MODEL=<nom du modèle choisi>
DATABASE_URL=postgresql+psycopg://agent:change-me@db:5432/agent
DB_PASSWORD=change-me
INTERNAL_EMAIL_DOMAIN=exemple.com
APPROVAL_TIMEOUT_HOURS=24
CONFIDENCE_THRESHOLD=0.6
IMAP_HOST=
IMAP_USER=
IMAP_PASSWORD=
WEBHOOK_TOKEN=change-me
```

Le modèle se télécharge une fois avec `docker compose exec ollama ollama pull <modèle>`. Sur une machine avec GPU NVIDIA, ajouter la réservation de GPU au service `ollama`.

---

## 20. Stratégie de tests

| Niveau | Contenu | LLM |
|---|---|---|
| Unitaires | Schémas, registre d'outils, chaque outil, `risk_gate` | Aucun |
| Agents | Chaque agent avec un LLM simulé renvoyant des réponses fixes | Simulé |
| Graphe | Parcours complets : cas simple, clarification, approbation, refus, échec d'outil | Simulé |
| Sécurité | Tentative d'exécution d'un outil à risque élevé sans approbation : doit échouer | Aucun |
| Bout en bout | 10 scénarios avec le vrai modèle | Réel |
| Évaluation | `eval/run_eval.py` sur le jeu annoté | Réel |

Le LLM simulé est indispensable : il rend les tests rapides et reproductibles, et permet à l'agent de code de vérifier son travail sans dépendre du modèle.

---

## 21. Plan de réalisation et critères d'acceptation

| Étape | Contenu | Terminé quand |
|---|---|---|
| 1 | Dépôt, configuration, `schemas.py`, `llm.py` avec relance | 5 phrases donnent 5 objets `Intent` valides ; tests unitaires verts |
| 2 | Base, modèles, registre d'outils, 11 outils, `audit_log` | `pytest tests/tools` vert ; chaque appel laisse une ligne d'audit |
| 3 | Routeur, clarificateur, jeu d'évaluation de 80 messages | `run_eval.py` affiche l'exactitude de l'intention et le F1 |
| 4 | Planificateur, `risk_gate`, graphe sans validation, exécuteur unique | « Crée une tâche… » produit une ligne dans `tasks` |
| 5 | Nœud `approval`, checkpointer, routes `/approvals` | Un `email.send` reste bloqué, puis s'exécute après approbation, y compris après redémarrage de l'API |
| 6 | API complète, interface Streamlit à trois pages | Démonstration manuelle des 4 intentions principales |
| 7 | Quatre agents métier, canaux email et webhook | Les tests de graphe passent avec les agents spécialisés |
| 8 | Docker Compose, README, évaluation comparée de 2 modèles | `docker compose up` suffit ; tableau de résultats dans le README |

---

## 22. Compromis et évolutions

| Décision | Gain | Coût | À revoir si |
|---|---|---|---|
| LLM local 7–8B | Confidentialité, coût nul | Raisonnement limité | Les mesures restent sous les cibles : essayer un modèle plus grand ou un affinage |
| Graphe explicite | Prévisible, testable | Peu flexible | Les demandes sortent souvent du périmètre |
| Interrogation périodique côté interface | Simple | Délai de 2 s | Besoin de temps réel : passer aux WebSockets |
| Applications simulées | Démonstration fiable | Moins réaliste | Du temps reste : brancher Gmail ou Trello derrière la même interface d'outil |
| Tâche de fond FastAPI | Aucune dépendance | Pas de reprise des tâches en cours hors checkpoints | Plusieurs utilisateurs : ajouter une file (Redis + worker) |

Pistes d'extension : mémoire des préférences par utilisateur, recherche documentaire (RAG) pour enrichir les emails et rapports, serveur MCP pour exposer les outils, entrée vocale.
