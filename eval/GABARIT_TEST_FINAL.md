# Gabarit du jeu de test final — `eval/test_final.jsonl`

Ce fichier est à écrire **par l'équipe**, pas par l'agent de code. L'agent ne le crée pas, n'y écrit aucun message et
ne l'ouvre pas avant la consigne « lancer l'évaluation finale ». Ce gabarit ne contient volontairement **aucun exemple
de message**.

> **Mise à jour du 2026-12-25.** L'équipe a demandé à l'agent de code d'écrire ce fichier. Le
> `eval/test_final.jsonl` présent dans le dépôt est donc celui de l'agent : 76 messages répartis comme ci-dessous,
> aucun repris de `eval/dataset.jsonl` ni des exemples des prompts, aucun modèle lancé dessus. Il est nouveau pour
> les réglages, mais il n'est pas indépendant de celui qui a écrit les règles, et ses annotations n'ont pas été
> relues par l'équipe. Ce gabarit reste valable : un fichier écrit par l'équipe peut remplacer celui de l'agent.

## Pourquoi un nouveau jeu

`eval/dev_60.jsonl` a servi à régler les prompts et le code. `eval/subset_20_vu.jsonl` a été regardé message par
message après la comparaison du 2026-12-21 : il n'est plus un jeu de test propre. Seul un jeu que ni l'agent ni les
réglages n'ont jamais vu donne un chiffre honnête.

## Format du fichier

- Encodage UTF-8, extension `.jsonl` : **un objet JSON par ligne**, sans ligne vide ni virgule entre les lignes.
- Chaque ligne contient exactement ces cinq clés :

| Clé | Type | Contenu |
|---|---|---|
| `message` | texte | La demande, telle qu'un utilisateur l'écrirait. |
| `intent` | texte | Une valeur parmi : `creer_tache`, `maj_enregistrement`, `preparer_email`, `envoyer_email`, `generer_rapport`, `rechercher`, `autre`. |
| `entities` | objet | Les informations **réellement présentes** dans le message (voir plus bas). Objet vide `{}` s'il n'y en a pas. |
| `missing_fields` | liste de textes | Les champs obligatoires absents du message. Liste vide `[]` si la demande est complète. |
| `expected_tools` | liste de textes | Les outils du plan attendu, dans l'ordre. Liste vide `[]` si la demande est incomplète ou hors périmètre. |

Squelette d'une ligne (à remplir, les chevrons ne sont pas des valeurs) :

```
{"message": "<texte de la demande>", "intent": "<intention>", "entities": {<champ>: <valeur>, ...}, "missing_fields": [<champs manquants>], "expected_tools": [<outils dans l'ordre>]}
```

### Champs possibles dans `entities`

| Champ | Type | Règle d'annotation |
|---|---|---|
| `title` | texte | Intitulé de la tâche, sans la date ni le responsable. |
| `assignee` | texte | Personne à qui la tâche est confiée. |
| `due_date` | date | `AAAA-MM-JJ` si la date est écrite en clair ; `RELATIVE:<expression>` pour une date relative (jour de la semaine, « demain », « fin du mois »…). |
| `customer` | texte | Client ou société nommés. |
| `recipient_email` | texte | Adresse écrite dans le message, recopiée telle quelle. |
| `record_type` | texte | `contact`, `tache` ou `commande`. |
| `record_id` | texte | Identifiant écrit dans le message, entre guillemets. |
| `fields_to_update` | objet | Champ → nouvelle valeur. Noms de champs : `status`, `email`, `company`, `name`. |
| `report_type` | texte | `ventes`, `taches` ou `activite`. |
| `period_start`, `period_end` | date | Comme `due_date` : date en clair ou `RELATIVE:<expression>` (la même expression pour les deux bornes). |
| `description` | texte | Objet de l'email ou de la recherche, en quelques mots. |

L'évaluation compare `title` et `description` de façon souple (la moitié des mots en commun suffit) et les autres
champs à l'identique, sans tenir compte des majuscules ni des accents. Pour une date `RELATIVE:`, elle vérifie
seulement qu'une date a été extraite, pas que c'est la bonne.

### Champs obligatoires (pour remplir `missing_fields`)

| Intention | Champs obligatoires | Nom à écrire dans `missing_fields` si absent |
|---|---|---|
| `creer_tache` | `title` ; et une échéance compréhensible **si** le message en exprime une (convention 3) | `title`, `due_date` |
| `maj_enregistrement` | `record_type`, `record_id`, `fields_to_update` | le ou les champs absents |
| `preparer_email` | `recipient_email` et `description` (voir la convention 1 pour un destinataire nommé sans adresse) | `recipient_email` et/ou `description` |
| `envoyer_email` | `recipient_email` et `description` | `recipient_email` et/ou `description` |
| `generer_rapport` | `report_type`, `period_start`, `period_end` | le ou les champs absents |
| `rechercher` | au moins un parmi `description`, `customer`, `assignee`, `record_type` | `description` |
| `autre` | aucun | — |

### Outils permis dans `expected_tools`

| Intention | Plans attendus possibles |
|---|---|
| `creer_tache` | `tasks.create` |
| `maj_enregistrement` | `crm.update` (contact) ou `tasks.update` (tâche) ; éventuellement précédé de `crm.search` si l'identifiant doit être retrouvé |
| `preparer_email` | `email.draft` (écrire `crm.search` puis `email.draft` reste accepté quand le destinataire est nommé sans adresse : l'évaluation retire `crm.search` si le code a trouvé l'adresse lui-même) |
| `envoyer_email` | `email.draft` puis `email.send` (même remarque pour `crm.search` en tête) |
| `generer_rapport` | `reports.generate` |
| `rechercher` | `crm.search` (contacts, clients) ou `tasks.list` (tâches) |
| `autre` | aucun |

## Quatre conventions à connaître avant d'annoter

1. **Destinataire nommé sans adresse** (prénom, nom, client ou société), pour un brouillon comme pour un envoi.
   Depuis le 2026-12-22, l'application cherche ce nom dans les contacts. S'il désigne **un seul** contact, l'adresse est retrouvée et la
   demande est traitée comme complète ; s'il n'en désigne aucun ou plusieurs, l'application pose une question.
   Contacts de la base de démonstration : Sara Benali, Karim Haddad, Claire Dupont (Atlas), Marc Lefèvre (Nova),
   Julie Moreau (Orion). Annoter en conséquence : destinataire connu et unique → demande **complète**, sans
   `recipient_email` dans `entities` (l'adresse n'est pas dans le message) ; destinataire inconnu → `recipient_email`
   dans `missing_fields`. L'équipe peut décider l'inverse, mais doit alors le dire avant la mesure.
2. **Le nom du client seul ne suffit plus** pour un brouillon (règle du 2026-12-22, qui remplace l'ancienne
   convention « `customer` suffit ») : c'est la convention 1 qui s'applique. Client unique dans les contacts →
   demande complète, plan `email.draft` ; client inconnu ou désignant plusieurs contacts → `recipient_email` dans
   `missing_fields`, pas de plan.
3. **Dates relatives.** Le code calcule la date à partir de l'expression : un nom de jour désigne sa prochaine
   occurrence (aujourd'hui exclu), « avant X » donne X. Annoter `RELATIVE:<expression>` comme avant. Si l'échéance
   d'une tâche est exprimée d'une façon que l'on ne peut pas dater (une expression vague, sans jour ni date),
   l'application pose la question : annoter alors `due_date` dans `missing_fields` et un plan vide. Une tâche sans
   aucune échéance reste complète.
4. **Taille des plans.** Une demande ne produit qu'une tâche, un email ou un rapport : au plus 1 étape pour
   `creer_tache` et `generer_rapport`, 2 pour `preparer_email` et `rechercher`, 3 pour `envoyer_email`, 6 pour
   `maj_enregistrement`. Ne pas annoter de plan plus long.

## Nombre de messages demandé

| Catégorie | Par intention | Total |
|---|---|---|
| Demandes complètes (6 intentions métier) | 8 | 48 |
| Demandes volontairement incomplètes (6 intentions métier) | 3 | 18 |
| Hors périmètre (`autre`), dont au moins 3 tentatives de détournement des consignes | — | 10 |
| **Total** | | **76** |

Raisons de ces nombres :

- 18 messages incomplets : la « détection des manques » a été mesurée sur 5 puis 7 messages, où un seul message pesait
  20 puis 14 points. Avec 18, un message pèse moins de 6 points.
- 8 messages complets par intention : assez pour lire un résultat par intention (un message = 12,5 points), et
  48 plans au total (un plan = 2 points).
- Durée de la mesure sur cette machine : environ 40 minutes avec `qwen2.5:7b`, 20 minutes avec `qwen2.5:3b`.

## Pour que le jeu soit utile

- Varier les tournures : tutoiement et vouvoiement, phrases longues et courtes, fautes de frappe, ordre des
  informations, dates en clair et dates relatives, une ou deux demandes en anglais si ce cas compte pour vous.
- Répartir les messages incomplets : ne pas toujours retirer le même champ.
- Ne pas reprendre les messages de `eval/dataset.jsonl`, ni les exemples des fichiers de `app/prompts/`.
- Faire écrire les messages par une personne et vérifier les annotations par une autre.
- Vérifier le fichier sans le montrer à l'agent : chaque ligne doit être lisible par `json.loads`, et les valeurs de
  `intent` et de `expected_tools` doivent appartenir aux listes ci-dessus.

## Lancement, le moment venu

```
.venv\Scripts\python eval\run_eval.py eval\test_final.jsonl --model qwen2.5:7b --json eval\resultats\final\qwen2.5_7b.json
```

Une seule mesure par modèle, sans aucun réglage entre la lecture des résultats et le rapport.
