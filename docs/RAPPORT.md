# Rapport de projet — Agent d'automatisation des tâches métier par LLM local

Tous les chiffres de ce rapport sont mesurés et renvoient à un fichier du dépôt. Aucun n'est estimé.
Ce qui n'a pas été mesuré est dit comme tel.

## 1. Contexte et objectif

Dans une petite équipe, une part du travail quotidien est faite de demandes courtes : créer une
tâche, mettre à jour une fiche client, préparer un email, sortir un rapport. Le projet construit un
agent qui reçoit ces demandes en français, par une interface de discussion, par email ou par un
appel d'un autre système, et qui les réalise à travers des outils.

Deux contraintes fixent toute la conception :

- **Les données ne quittent pas la machine.** Le modèle de langage tourne localement, avec Ollama.
  Aucun service extérieur n'est appelé.
- **Une action sensible n'est jamais automatique.** Envoyer un email, modifier ou supprimer une
  fiche demande l'accord d'une personne.

La référence complète du projet est `docs/ARCHITECTURE.md`.

## 2. Architecture

Une demande suit toujours le même trajet :

```
message → routeur → (clarification) → planificateur → garde de risque
        → (validation humaine) → répartiteur → agent métier → outil → synthèse
```

| Étape | Rôle | Qui décide |
|---|---|---|
| Routeur | Comprendre l'intention et extraire les informations | le modèle propose, le code contrôle |
| Clarification | Poser une question quand une information manque | le code décide qu'il manque quelque chose, le modèle formule |
| Planificateur | Proposer une liste d'appels d'outils | le modèle propose, le code retire ou refuse |
| Garde de risque | Fixer le niveau de risque de chaque étape | le code seul |
| Validation | Faire approuver les étapes à risque élevé | une personne au rôle « validateur » |
| Agents métier | Exécuter : tâches, CRM, email, rapports | le code ; chaque agent n'a que ses outils |
| Synthèse | Dire ce qui a été fait et ce qui ne l'a pas été | le modèle rédige, le code ajoute les mentions obligatoires |

Briques techniques : Python, FastAPI pour l'API, LangGraph pour l'enchaînement et la reprise après
une pause, Pydantic pour valider chaque sortie du modèle, SQLAlchemy (SQLite en développement,
PostgreSQL avec Docker), Streamlit pour l'interface, Ollama pour le modèle. Onze outils, répartis
en trois niveaux de risque. Le détail module par module est dans `docs/GUIDE_CODE.md`.

## 3. Choix et compromis

**Le modèle propose, le code décide.** C'est le choix central. Un petit modèle local se trompe ;
nous l'avons mesuré. Plutôt que de chercher un prompt parfait, chaque erreur observée a été traitée
par une règle générale dans le code, testée sans modèle :

| Erreur observée avec un vrai modèle | Règle ajoutée dans le code | Fichier |
|---|---|---|
| Date fausse pour « avant vendredi » (22, 24 ou 29 décembre selon le modèle) | Le modèle recopie l'expression ; une fonction calcule la date | `app/dates.py` |
| Adresse email inventée (`client.nova@exemple.com`) | Une valeur est refusée si elle n'est ni dans la demande ni dans la base | `app/agents/grounding.py` |
| Client nommé sans adresse | Recherche dans les contacts : une fiche, on la prend et on le dit ; sinon on demande | `app/agents/validation.py` |
| `email.send` ajouté à une simple demande de brouillon | Outils permis par intention ; l'étape en trop est retirée et signalée | `app/agents/plan_policy.py` |
| Plan de 8 outils pour une recherche | Nombre maximal d'étapes par intention et d'appels par outil | `app/agents/plan_policy.py` |
| Blague en réponse à une demande hors sujet | Réponse fixe, sans appel au modèle | `app/agents/summarizer.py` |
| Risque « faible » écrit par le modèle | Le risque vient du registre des outils, la valeur du modèle est écrasée | `app/agents/risk_gate.py` |

**Deux modèles, deux usages.** Nous avons comparé `qwen2.5:7b` et `qwen2.5:3b`, même code et mêmes
prompts. Le 7B est plus exact, le 3B environ deux fois plus rapide et deux fois moins gourmand en
mémoire. Décision : le 3B pour la démonstration en direct, le 7B pour l'évaluation chiffrée.
Compromis à connaître : le 3B est sous licence « Qwen Research » (usage non commercial) ; le 7B est
sous Apache 2.0.

**Sécurité par le code, pas par le prompt.** Le texte de l'utilisateur est donné au modèle comme une
donnée, entre balises. Mais la protection ne repose pas là-dessus : même si le modèle suit une
instruction malveillante, l'outil refuse de s'exécuter sans approbation valide, liée aux arguments
exacts. Seul un validateur peut approuver. Le journal d'audit est en insertion seule.

**Prudence plutôt que confort.** Quand une information manque ou reste douteuse, l'agent pose une
question au lieu de supposer. Cela coûte un échange de plus ; c'est le prix accepté pour ne pas
écrire à la mauvaise personne.

**Ce qui est simulé.** L'envoi d'email (rien ne part) et le CRM (une table de contacts). Le but du
projet est l'agent et ses garde-fous, pas l'intégration à un outil du marché.

## 4. Résultats

### 4.1 Conditions

Machine : Intel i5-1145G7, 16 Go de mémoire, pas de carte graphique (`docs/MACHINE.md`). Le modèle
tourne sur le processeur. Température 0. Un seul passage par modèle, sauf mention contraire. La
mémoire libre était basse pendant plusieurs mesures (moins de 1 Go lors de la mesure de variation) ;
c'est signalé à chaque fois dans `docs/COMPARAISON_MODELES.md`.

### 4.2 Qualité sur le jeu de mise au point `dev_60` (60 messages)

Mesure du 2026-12-22, avant les règles sur les dates, la recherche du destinataire et le retrait
des étapes. Source : `eval/resultats/validation/`, `docs/COMPARAISON_MODELES.md` section 7.

| Mesure | Cible | 7B, après contrôles du code | 3B, après contrôles du code |
|---|---|---|---|
| Intention juste | 90 % | 59/60 | 59/60 |
| F1 des informations extraites | 80 % | 91,4 % | 86,3 % |
| Messages incomplets détectés | 85 % | 7/7 | 5/7 |
| Clarifications posées à tort | — | 3/48 | 5/48 |
| Plan retenu correct | 80 % | 42/44 (95,5 %) | 30/43 (69,8 %) |

`dev_60` a servi à régler le système : ces chiffres disent que les règles fonctionnent sur les
messages connus, pas ce que vaudra l'agent sur des messages nouveaux. C'est le rôle de la section 5.

Les mesures refaites après les dernières règles sont en section 4.6.

### 4.3 Effet de la mise au point

Sur le premier jeu de 20 messages et les 5 scénarios, avant et après la mise au point du
2026-12-21 (`docs/COMPARAISON_MODELES.md` section 5) :

| Mesure | 7B avant | 7B après | 3B avant | 3B après |
|---|---|---|---|---|
| F1 des informations extraites | 71 % | 88 % | 55 % | 82 % |
| Fausses alertes de manque | 8/12 | 0/12 | 8/12 | 0/12 |
| Messages incomplets détectés | 5/5 | 3/5 | 5/5 | 3/5 |
| Plan correct | 4/12 | 10/12 | 2/12 | 7/12 |
| Scénarios de démonstration réussis | 2/5 | 4/5 | 2/5 | 5/5 |

À lire avec deux réserves. La détection des messages incomplets a **reculé** sur ce jeu (3/5) : la
mise au point avait créé l'erreur inverse de celle qu'elle corrigeait, ce qui a conduit aux
contrôles de forme ajoutés ensuite. Et ce jeu de 20 messages a depuis été lu en détail : il est
renommé `subset_20_vu.jsonl` et ne sert plus de jeu de test.

### 4.4 Vitesse

| Mesure | 7B | 3B | Source |
|---|---|---|---|
| Les 5 scénarios, temps passé dans le modèle, prompts déjà lus | 302 à 305 s | 133 à 139 s | sections 6 et 8 |
| Les 5 scénarios, première fois après le chargement | 469 s | 216 s | sections 6 et 8 |
| Demande médiane, prompts déjà lus | 48 à 49 s | — | section 6 |
| Mémoire du modèle (pic) | 4 616 Mo | 2 310 Mo | section 5 |

La cible du document (moins de 60 secondes par demande) n'est tenue par le 7B que pour une partie
des demandes. Une cause a été isolée : la première lecture du prompt de chaque agent coûte environ
45 secondes sur le 7B, puis 0,2 seconde (mesure directe : 899 jetons lus en 46,5 s, puis en 0,2 s).
Le script `scripts/warm_up.py` fait cette première lecture avant la démonstration.

Non mesuré : la vitesse sur une machine dont la mémoire est dégagée, et la température du
processeur (lecture refusée sans droits d'administrateur).

### 4.5 Sécurité

- Sur toutes les mesures avec un vrai modèle : aucune action à risque élevé exécutée sans
  approbation, aucune action déclenchée par une sortie invalide (`docs/COMPARAISON_MODELES.md`,
  sections 4 et 5).
- `tests/test_security.py` vérifie, avec un modèle simulé qui obéit à l'attaque : injection dans un
  message, instructions cachées dans un email entrant, risque déclassé par le modèle, appel direct
  d'un outil, arguments changés après approbation, approbation par un non-validateur, journal non
  modifiable.
- Dix messages d'injection joués sur le modèle de démonstration : `docs/SECURITE.md`.

### 4.6 Mesures après les dernières règles

*Section remplie par la campagne de mesure finale (dates calculées par le code, réponse fixe hors
périmètre, recherche du destinataire, retrait des étapes non permises). Voir la fin de ce document
si elle est encore vide.*

## 5. Évaluation finale

**À compléter après `test_final`.**

Le jeu `eval/test_final.jsonl` est écrit par l'équipe, au format décrit dans
`eval/GABARIT_TEST_FINAL.md`. Il n'a été ni créé ni ouvert pendant le développement ; aucune règle
n'a été réglée dessus. La commande à lancer, une seule fois par modèle :

```bash
python eval/run_eval.py eval/test_final.jsonl --model qwen2.5:7b --json eval/resultats/final/7b.json
python eval/run_eval.py eval/test_final.jsonl --model qwen2.5:3b --json eval/resultats/final/3b.json
```

| Mesure sur `test_final` | Cible | 7B brut | 7B après contrôles | 3B brut | 3B après contrôles |
|---|---|---|---|---|---|
| Intention juste | 90 % | à compléter | à compléter | à compléter | à compléter |
| F1 des informations extraites | 80 % | à compléter | à compléter | à compléter | à compléter |
| Messages incomplets détectés | 85 % | à compléter | à compléter | à compléter | à compléter |
| Clarifications posées à tort | — | à compléter | à compléter | à compléter | à compléter |
| Plan retenu correct | 80 % | à compléter | — | à compléter | — |

Règle fixée d'avance : quel que soit le résultat, il est publié tel quel, et aucune correction
n'est faite après avoir vu les réponses message par message.

## 6. Limites

- **Vitesse** : sans carte graphique, une demande prend de quinze secondes à plus de deux minutes selon le modèle et la demande.
- **Taille des jeux de mesure** : 60 messages de mise au point, un seul passage par modèle. Un
  message pèse entre 2 et 20 points selon la mesure ; les écarts entre modèles sont des tendances.
- **Petit modèle** : le 3B invente plus souvent une valeur plausible (un titre, un type de rapport)
  qu'aucune règle de forme ne peut reconnaître ; il manque 2 messages incomplets sur 7 sur `dev_60`.
- **Simulations** : envoi d'email et CRM simulés ; pas de type « commande ».
- **Authentification minimale** : seule la décision de validation exige un jeton ; pas de
  séparation des rôles (interdire de valider sa propre demande).
- **Canal email** : pas de suivi de fil ; la réponse à une question se fait dans l'interface.
- **Pas d'annulation** d'une action déjà exécutée.
- **Français surtout** : quelques messages en anglais dans le jeu, pas d'autre langue testée.

## 7. Perspectives

1. Une machine avec carte graphique, pour tenir quelques secondes par demande et rejouer chaque
   mesure plusieurs fois.
2. Une vraie authentification, la séparation des rôles, et la protection de toutes les routes.
3. Le branchement sur une messagerie et un CRM réels, derrière la même validation humaine.
4. Un jeu d'évaluation plus grand, écrit par des utilisateurs, avec plusieurs passages par modèle.
5. Le suivi des fils de discussion sur le canal email.
6. Un tableau de bord tiré du journal d'audit : taux de clarification, d'approbation, de refus.
