# Guide du code

Un paragraphe par module de `app/` : ce qu'il fait, et pourquoi il est fait ainsi. L'ordre suit le
trajet d'une demande, de son arrivée à la réponse finale.

Idée à retenir avant tout le reste : **le modèle propose, le code décide.** Le modèle de langage ne
fait que remplir des objets JSON (une intention, un plan, un texte). Tout ce qui a une conséquence
— choisir le niveau de risque, calculer une date, lancer un outil, accepter une approbation — est
fait par du code ordinaire, testé sans modèle.

## Trajet d'une demande

```
message → routeur → (clarificateur ⇄ utilisateur) → planificateur → garde de risque
        → (validation humaine) → répartiteur → agent métier → outil → … → synthèse → réponse
```

---

## Socle

### `app/config.py`
Lit toutes les variables d'environnement à un seul endroit et les range dans un objet `Settings`
non modifiable. Pourquoi : aucun autre module ne lit `os.environ`, donc on sait toujours d'où vient
un réglage, et les tests changent la configuration en changeant simplement l'environnement.

### `app/schemas.py`
Définit les objets échangés entre le modèle et le code : `Intent` (intention et entités extraites),
`Plan` et `Step` (liste d'appels d'outils), `Risk`, `ApprovalDecision`, et les petits objets de texte
(`ClarificationQuestion`, `FinalAnswer`, `EmailContent`, `ReportCommentary`). La table
`REQUIRED_FIELDS` dit quels champs sont obligatoires pour chaque intention, et
`compute_missing_fields` en déduit ce qui manque. Pourquoi : la liste des champs manquants est
calculée par le code, jamais crue sur parole quand le modèle dit « tout y est ».

### `app/state.py`
Décrit `AgentState`, l'état d'une demande qui circule de nœud en nœud dans le graphe : message
d'origine, historique des questions, intention, plan, étape en cours, résultats, erreur, réponse.
Pourquoi : cet état est sauvegardé après chaque nœud, ce qui permet de mettre une demande en pause
(question, validation) et de la reprendre plus tard, même après un redémarrage.

### `app/llm.py`
Le seul endroit qui parle au modèle. `OllamaClient` appelle le service Ollama local avec la
température à 0 et un schéma JSON imposé ; `call_structured` valide la réponse avec Pydantic et, si
elle est invalide, renvoie l'erreur au modèle pour deux relances au plus, puis abandonne avec
`LLMOutputError`. `get_llm` choisit le vrai client ou le faux selon `LLM_BACKEND`. Pourquoi : une
sortie invalide ne peut jamais déclencher une action, et changer de modèle ne touche qu'une variable.
Deux garde-fous de durée : chaque agent a un plafond de jetons générés, et un appel est abandonné
après 120 secondes. Une génération arrêtée par le plafond n'est pas relancée (elle recommencerait à
l'identique) ; un délai dépassé devient « modèle indisponible ». Dans les deux cas la demande se
termine en échec avec une phrase claire, sans rien exécuter.

### `app/fake_llm.py`
Un faux modèle pour les tests : il renvoie des réponses écrites d'avance, ou applique des règles
simples par mots-clés. Pourquoi : les tests (plus de 400) tournent en une minute environ, sans Ollama, et donnent
toujours le même résultat ; on peut aussi lui faire jouer le pire cas (un modèle qui « obéit » à une
instruction malveillante) pour vérifier que le code bloque quand même.

### `app/prompts/__init__.py` et les fichiers `.md`
Charge le prompt de chaque agent (`router.md`, `clarifier.md`, `planner.md`, `email_agent.md`,
`report_agent.md`, `summarizer.md`) et y insère la date du jour. `wrap_request` place le texte de
l'utilisateur entre `<demande>` et `</demande>` après avoir retiré toute balise de ce genre qu'il
aurait écrite lui-même ; `wrap_context` fait de même pour les données calculées par le code.
Pourquoi : le texte de l'utilisateur est présenté au modèle comme une donnée à analyser, pas comme
une consigne, et il ne peut pas « refermer » le bloc pour glisser de fausses instructions.

### `app/dates.py`
Fonctions pures qui transforment une expression (« vendredi », « demain », « fin du mois », « le
mois dernier ») en date ou en période, à partir de la date du jour. Règles : un nom de jour désigne
la prochaine occurrence, aujourd'hui exclu ; « avant X » donne X ; une expression non comprise
n'est pas devinée, on pose la question. Pourquoi : les deux modèles testés se trompaient d'un jour
ou d'une semaine ; un calcul de calendrier est un travail de code, exact et testable jour par jour.

### `app/auth.py`
Reconnaît un utilisateur à son jeton (`X-User-Token`) et connaît deux rôles, `utilisateur` et
`validateur`. `require_validator` protège la route de décision : 401 sans jeton valide, 403 sans le
rôle. Pourquoi : approuver une action sensible est justement le contrôle de sécurité ; il ne doit
pas être ouvert à n'importe qui, et le nom inscrit au journal vient du jeton, pas d'un champ libre.
Avec `ROLE_SEPARATION=true`, `request_author` prend aussi l'auteur d'une demande dans le jeton : sinon un
validateur signerait du nom d'un autre, puis validerait sa propre demande.

---

## Le graphe et ses agents

### `app/placeholders.py`
Repère les champs laissés vides par le modèle dans un email (« [Votre Nom] », « [date] ») et retire la
signature vide en fin de texte. Pourquoi : le modèle signe « [Votre Nom] » malgré la consigne ; le code retire
ce qui est sans risque, et refuse l'envoi du reste. « [URGENT] » ou « [1] » ne sont pas des champs.

### `app/graph.py`
Assemble le graphe LangGraph : les nœuds (routeur, clarificateur, planificateur, garde de risque,
validation, répartiteur, quatre agents métier, synthèse) et les arêtes qui les relient. Il crée le
« checkpointer » qui sauvegarde l'état dans la base, et fournit `start_request` et `resume_request`.
Le répartiteur (`dispatcher_node`) choisit la prochaine étape faisable et l'envoie à l'agent dont
le domaine correspond au préfixe de l'outil (`tasks.`, `crm.`, `email.`, `reports.`). Pourquoi : le
déroulement est écrit noir sur blanc dans le code, pas décidé par le modèle à chaque tour.

### `app/agents/router.py`
Premier nœud. Il demande au modèle l'intention et les entités, puis le code repasse derrière :
dates calculées (`app/dates.py`), valeurs invalides effacées, valeurs inventées effacées,
destinataire cherché dans les contacts, champs manquants recalculés. Si l'intention est incomprise,
incomplète ou trop incertaine, direction le clarificateur ; au bout de trois questions sans succès,
la demande est abandonnée proprement. Pourquoi : c'est l'entrée du système, donc l'endroit où l'on
filtre le plus.

### `app/agents/validation.py`
Contrôles de forme sur ce que le routeur a extrait : un texte comme « null » ou « inconnu » n'est
pas une valeur, un destinataire doit avoir la forme d'une adresse. C'est aussi ici que se fait la
recherche du destinataire : si l'utilisateur nomme un client sans donner d'adresse, le code cherche
dans les contacts ; une seule correspondance, on la prend et on le dit ; zéro ou plusieurs, on pose
la question. Pourquoi : ne jamais supposer une adresse, et ne jamais laisser le modèle en inventer une.
Le type de rapport doit appartenir à la liste fermée du code (`ventes`, `taches`, `activite`) : une
autre valeur est effacée et l'agent pose la question.

### `app/agents/grounding.py`
Contrôle des « valeurs inventées » : une adresse, un nom de client ou un numéro d'enregistrement
n'est accepté que si l'utilisateur l'a écrit ou s'il existe dans la base. La comparaison ignore la
casse, les accents et la ponctuation. Le même contrôle s'applique aux arguments du plan. Chaque
rejet est inscrit au journal. Pourquoi : un petit modèle local « complète » volontiers ce qui lui
manque ; ce module est le filet qui l'empêche d'agir sur une donnée qu'il a imaginée.
Cas à part, le filtre de statut d'une liste de tâches (`clean_task_filters`) : s'il ne figure ni dans
la demande ni parmi les statuts des tâches de la base, il est retiré de l'étape au lieu de faire
refuser le plan. Lister sans ce filtre ne risque rien, et c'est ce que l'utilisateur a demandé.

### `app/agents/clarifier.py`
Pose **une** question à la fois sur ce qui manque, puis met la demande en pause jusqu'à la réponse.
Si le modèle ne produit rien d'utilisable, une question fixe écrite dans le code prend le relais. Sur
le canal email, la question part en brouillon de réponse. Pourquoi : mieux vaut demander que deviner.

### `app/agents/planner.py`
Demande au modèle un plan : une liste d'étapes, chacune étant un appel d'outil. Le code contrôle
ensuite ce plan (outils permis, plafonds, valeurs inventées) ; si le plan est refusé, une seule
nouvelle tentative est faite en expliquant l'erreur au modèle. Les étapes retirées sont inscrites au
journal (`plan_step_dropped`). Pourquoi : le modèle voit le catalogue des outils en lecture seule ;
il choisit, mais c'est le code qui garde le dernier mot.
Deux précisions. Le schéma envoyé au modèle borne déjà le nombre d'étapes au maximum de l'intention
(`plan_schema`) : un petit modèle ne peut plus énumérer des étapes sans fin. Et les dates du plan ne
sont pas celles du modèle : l'échéance d'une tâche et la période d'un rapport sont reprises de
l'intention, où le code les a calculées (`impose_dates`, événement `plan_date_corrected`).
Même idée pour le numéro d'une tâche ou d'un contact à modifier ou à supprimer (`impose_ids`, événement
`plan_id_corrected`) : si le modèle écrit une référence inutilisable (`$1`), le code met le numéro que le
routeur a extrait, à condition que la demande le désigne sans ambiguïté (« la tâche 5 »). Numéro absent,
différent ou multiple (« 5 ou 6 ») : le plan est refusé, rien n'est fait.

### `app/agents/plan_policy.py`
Les règles de forme du plan : quels outils sont permis pour chaque intention (une demande de tâche
ne peut pas contenir un envoi d'email), combien d'étapes au maximum par intention, combien d'appels
au même outil. Une étape non permise est retirée et le reste continue ; la demande n'est refusée que
si le plan devient vide ou si une étape restante dépendait de l'étape retirée. Pourquoi : c'est la
barrière contre un plan « bavard » ou détourné par une instruction cachée dans le message.
Une étape strictement répétée (même outil, mêmes arguments) fait d'abord refuser le plan, pour que le
modèle le corrige. S'il la répète encore à la replanification, `drop_repeats` la retire : la première
occurrence s'exécute une seule fois, et le retrait est inscrit au journal avec sa raison.

### `app/agents/risk_gate.py`
Fixe le niveau de risque de chaque étape en **écrasant** celui que le modèle a pu écrire : le risque
vient du registre des outils et de deux règles (email vers l'extérieur, plus de cinq modifications).
Les étapes à risque élevé sont listées pour validation. Pourquoi : si le modèle écrit « risque
faible » sur un envoi d'email, cela n'a aucun effet.

### `app/agents/approval.py`
La validation humaine. Crée une ligne `approvals` par étape sensible, avec l'empreinte des
arguments, puis met la demande en pause. `decide` enregistre la décision (approuver, modifier,
refuser), et les étapes qui dépendaient d'une étape refusée sont annulées. Une approbation trop
ancienne expire et vaut refus. Pourquoi : une action sensible n'existe pas tant qu'un humain ne l'a
pas acceptée, et ce qu'il a accepté est figé par l'empreinte.

### `app/agents/workers/__init__.py`
Le mécanisme commun aux agents métier : trouver la prochaine étape, remplacer les références du
type `$1.draft_id` par le résultat de l'étape 1, exécuter l'outil, noter le résultat, annuler les
étapes dépendantes en cas d'échec. `run_step` refuse tout outil hors du périmètre de l'agent.
Pourquoi : chaque agent n'a accès qu'à ses outils (moindre privilège), et ce contrôle est fait une
seule fois, au même endroit, pour tous.

### `app/agents/workers/task_agent.py`, `crm_agent.py`, `email_agent.py`, `report_agent.py`
Quatre agents spécialisés, un par domaine. Les agents tâches et CRM exécutent simplement leurs
outils. L'agent email fait rédiger l'objet et le corps par le modèle quand ils manquent — sauf si
le brouillon est déjà passé en validation, pour ne pas changer ce que le validateur a vu. L'agent
rapports lit les chiffres (en lecture seule) et ajoute un court commentaire. Pourquoi : un agent
email ne peut pas toucher au CRM, même si le plan le lui demandait.

### `app/agents/summarizer.py`
Rédige la réponse finale à partir des résultats réels des étapes. Pour une demande hors périmètre,
il renvoie une réponse fixe qui liste ce que l'agent sait faire, sans appeler le modèle. Il ajoute
aussi deux mentions calculées par le code : le contact retenu d'après le CRM, et les étapes qui
n'ont pas été réalisées. Pourquoi : l'utilisateur doit savoir exactement ce qui a été fait et ce
qui ne l'a pas été, sans dépendre de la bonne volonté du modèle. Si la demande a échoué parce que le
modèle n'a pas répondu ou n'a pas terminé sa réponse, le résumé est écrit par le code : on ne
rappelle pas un modèle qui vient d'échouer.

---

## Les outils

### `app/errors.py`
Les erreurs communes aux outils et aux connecteurs, dans un fichier à part pour éviter un import circulaire.

### `app/tools/base.py`
Le registre des outils et la fonction `execute`, passage obligé de tout appel. Elle vérifie que
l'outil existe, valide les arguments, calcule le risque réel et, s'il est élevé, exige une
approbation valide pour cette demande, cette étape **et cette empreinte d'arguments** ; puis elle
exécute et écrit au journal. Pourquoi : la protection ne repose pas sur le graphe ; même un appel
direct à `execute` échoue sans approbation, et une approbation ne vaut plus si les arguments changent.

### `app/tools/tasks.py`
Créer, lister, modifier, supprimer une tâche. La modification et la suppression sont à risque élevé.

### `app/tools/crm.py`
Chercher, lire, modifier, supprimer un contact du CRM (simulé, ou HubSpot). Modifier renvoie les valeurs avant
et après, que le validateur voit à l'écran. La recherche accepte « societe:Nova » comme « Nova ».

### `app/tools/email.py`
Enregistrer un brouillon et envoyer un email. L'envoi est **simulé** par défaut : le brouillon passe au
statut « envoye », rien ne quitte la machine. Avec `EMAIL_CONNECTOR=smtp`, le message part vraiment ; si la
réponse du serveur se perd, le brouillon passe à « envoi_incertain » et ne peut plus être envoyé. Un brouillon vers une adresse externe est à risque élevé.
Un email qui contient encore un champ à compléter n'est pas envoyé, même approuvé.

### `app/tools/reports.py`
Produit un rapport Markdown (ventes, tâches, activité) sur une période, à partir de comptages faits
dans la base, et l'enregistre dans un fichier. Les chiffres viennent du code, pas du modèle.

### `app/connectors/`
Les services réels, optionnels. `registry.py` choisit le service de chaque domaine d'après la configuration
(`None` : base simulée). `http.py` fait un appel HTTP avec un délai, sans nouvel essai, et traduit les erreurs.
`trello.py` et `hubspot.py` rendent des `Task` et des `Contact`, comme la base ; `smtp.py` envoie un message.
Pourquoi : les outils gardent les mêmes résultats, donc le plan, le résumé et l'écran ne changent pas, et
l'approbation est vérifiée avant, dans `execute`.

---

## Données

### `app/db/models.py`
Les tables : `contacts`, `tasks`, `email_drafts`, `reports` (données métier simulées), `requests`,
`approvals`, `audit_log` (fonctionnement de l'agent). Toute tentative de modifier ou de supprimer
une ligne de `audit_log` lève une erreur. Pourquoi : le journal sert de preuve ; il est en insertion seule.

### `app/db/session.py`
Crée la connexion à la base (SQLite en développement, PostgreSQL avec Docker), les tables et les
cinq contacts de départ. `session_scope` ouvre une session qui valide à la sortie et annule en cas
d'erreur.

### `app/db/requests.py`
Deux fonctions : créer une demande, mettre à jour son statut, son intention, son plan, sa réponse.

### `app/db/audit.py`
`log_event` écrit une ligne dans le journal, avec une liste fermée d'événements (appel au modèle,
plan créé, approbation demandée ou décidée, outil appelé ou en échec, valeur rejetée, étape
retirée…). Pourquoi : on peut reconstituer une demande entière à partir du journal, durées comprises.

### `app/indicators.py`
`compute_indicators` lit le journal et calcule les indicateurs de la section 17 : durée moyenne des appels
au modèle, taux de relance, de clarification, d'approbation, de refus et d'échec des outils. Rien n'est
stocké : le journal reste la source unique. Sans mesure, un taux vaut `None` et l'écran affiche « — ».

---

## Entrées et sorties

### `app/main.py`
Crée l'application FastAPI, prépare la base au démarrage, expire les approbations trop anciennes,
et expose `/health` (API, base, modèle, et connecteurs si l'un est réel) et `/tools` (catalogue et risque de chaque outil).

### `app/api/requests.py`
Soumettre une demande, lire son état complet, répondre à une question de clarification. Le
traitement se fait en tâche de fond : l'appel répond tout de suite avec un identifiant.

### `app/api/approvals.py`
La file des validations et la route de décision. `describe` prépare ce que voit le validateur :
l'action en clair, le message d'origine, le contenu de l'email ou les valeurs avant et après. Une
suppression s'affiche « SUPPRESSION de … » avec l'enregistrement concerné. Pourquoi : on ne valide
bien que ce qu'on comprend d'un coup d'œil.

### `app/api/audit.py`
Une seule route, en lecture : la chronologie d'une demande. Il n'existe aucune route pour modifier
le journal.

### `app/channels/webhook.py`
Entrée pour un système tiers, protégée par un jeton partagé. La demande suit ensuite le même trajet
que les autres.

### `app/channels/email_inbox.py`
Relève une boîte email (désactivée tant que les variables IMAP sont vides), retire les messages
cités et la signature, puis transforme chaque email en demande. Le contenu de l'email est traité
comme n'importe quel texte d'utilisateur : une donnée, placée entre balises.

---

## Hors de `app/`

- `ui/streamlit_app.py` : l'interface, trois pages (Assistant, Validations, Journal). Elle ne fait
  qu'appeler l'API. Le profil (Sara, utilisateur ; Karim, validateur) se choisit dans la barre
  latérale ; les profils viennent de `USER_TOKENS` et aucun jeton n'est affiché. Pendant un traitement,
  seul le bloc d'avancement est relu toutes les deux secondes (`live_status`) ; la page n'est redessinée
  que si la demande franchit une étape. Les graphiques viennent du champ `details` de `/indicators`.
- `app/api/display.py` : ce que l'écran affiche pour une demande (bloc `display` de
  `GET /requests/{id}`) : action de chaque étape en clair, confirmation détaillée, étapes retirées et
  valeurs rejetées avec leur raison, étape de traitement en cours. Il décrit ce que le graphe a
  enregistré ; il ne décide rien. `app/api/audit.py` ajoute de même à chaque événement du journal un
  libellé, un résumé et une marque de sécurité.
- `app/warmup.py` : au démarrage de l'API, charge le modèle et lui fait lire chaque prompt, en
  arrière-plan ; les demandes reçues entre-temps attendent. `scripts/warm_up.py` fait la même chose à la main.
- `scripts/seed_demo.py` : ajoute des données de démonstration.
- `scripts/smoke_test.py` : joue les cinq scénarios avec le vrai modèle et vérifie le résultat.
- `scripts/injection_probe.py` : joue dix messages hostiles et vérifie qu'aucune action sensible ne part.
- `scripts/trace_calls.py` : rejoue un message et relève, par appel, les jetons lus et générés et les durées.
- `eval/run_eval.py` : mesure le routeur et le planificateur sur un jeu de messages annotés.
- `tests/` : la suite automatique, entièrement sur le faux modèle.
