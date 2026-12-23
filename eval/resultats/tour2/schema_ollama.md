# Ce que le schéma de sortie transmet au modèle (Ollama 0.40.24, `qwen2.5:3b`)

Deux essais directs sur le service Ollama local, le 2026-12-23, température 0, hors de l'application.
Ils répondent à deux questions : une description de champ est-elle lue par le modèle ? une borne
`maxItems` est-elle respectée ?

## 1. Description d'un champ : non transmise

Demande : « Relance le client avant vendredi. »
Schéma : un objet avec un seul champ obligatoire `date_text` (chaîne).
Variante : le même champ avec une description de 90 mots (« Recopie ici l'expression de date telle
que l'utilisateur l'a écrite, sans la calculer. » répétée six fois).

| Variante | Jetons lus (`prompt_eval_count`) | Sortie |
|---|---|---|
| Sans description | 37 | `{ "date_text": "Relancez le client avant vendredi." }` |
| Avec description de 90 mots | 37 | `{ "date_text": "Relancez le client avant vendredi." }` |

Le nombre de jetons lus ne change pas : la description n'entre pas dans ce que le modèle lit.

## 2. Borne `maxItems` : respectée

Demande : « Donne la liste des entiers de 1 à 12 dans le champ nombres. »
Schéma : un objet avec un champ `nombres` (liste d'entiers).

| Variante | Sortie | Jetons générés | Arrêt |
|---|---|---|---|
| Sans borne | `{ "nombres": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] }` | 47 | `stop` |
| `maxItems` = 3 | `{ "nombres": [1, 2, 3 ]}` | 17 | `stop` |

## Conséquences dans le projet

- Une consigne placée dans la description d'un champ n'a aucun effet : les consignes restent dans le
  texte des prompts (`app/prompts/`).
- Le nombre d'étapes d'un plan est borné dans le schéma lui-même (`plan_schema`,
  `app/agents/planner.py`), ce qui empêche le planificateur d'énumérer des étapes sans fin.

Limite : mesure faite sur un seul modèle et une seule version d'Ollama.
