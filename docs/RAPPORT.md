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

**Le schéma contraint la forme, pas le sens.** Chaque appel impose au modèle un schéma JSON. Nous
avons vérifié ce que ce schéma transmet réellement, avec Ollama 0.40.24 et `qwen2.5:3b` :

| Essai | Résultat mesuré | Conséquence |
|---|---|---|
| Même demande, même schéma à un champ, sans puis avec une description de champ de 90 mots | 37 jetons lus dans les deux cas, sortie identique | La description d'un champ n'est pas transmise au modèle |
| Liste d'entiers demandée (« donne 12 nombres ») avec `maxItems` à 3 | 3 nombres rendus | Les bornes du schéma sont respectées à la génération |

Une consigne écrite dans la description d'un champ n'a donc aucun effet : la déplacer du prompt vers
le schéma revient à la supprimer. Nos consignes restent dans le texte du prompt, et le schéma sert à
ce qu'il sait faire : types, listes fermées, nombre maximal d'étapes d'un plan. Mesure faite sur ce
seul modèle et cette version d'Ollama ; à refaire si l'un des deux change. Détail des deux essais :
`eval/resultats/tour2/schema_ollama.md`.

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
tourne sur le processeur. Température 0. Un seul passage par modèle, sauf mention contraire. **La
mémoire libre était basse pendant toutes les mesures** (moins de 1 Go, pour un seuil visé de 2 Go) :
les durées sont pessimistes. C'est détaillé à chaque fois dans `docs/COMPARAISON_MODELES.md`.

### 4.2 Qualité sur le jeu de mise au point `dev_60` (60 messages)

Dernière mesure, nuit du 2026-12-22 au 2026-12-23, avec toutes les règles du code. Source :
`eval/resultats/bloc5/`, `docs/COMPARAISON_MODELES.md` section 9. Chiffres après les contrôles du code.

| Mesure | Cible | 7B | 3B |
|---|---|---|---|
| Intention juste | 90 % | 58/60 (96,7 %) | 59/60 (98,3 %) |
| F1 des informations extraites | 80 % | 87,7 % | 88,0 % |
| Messages incomplets détectés | 85 % | 7/7 | 5/7 (71 %) |
| Questions posées à tort | — | 0/48 | 1/48 |
| Plan retenu correct | 80 % | 47/47 (100 %) | 41/47 (87,2 %) |

Le 3B n'atteint pas la cible sur les messages incomplets : deux fois sur sept, il invente une valeur
plausible (un titre, un type de rapport) au lieu de signaler le manque.

`dev_60` a servi à régler le système : ces chiffres disent que les règles fonctionnent sur les
messages connus, pas ce que vaudra l'agent sur des messages nouveaux. C'est le rôle de la section 5.

La même mesure avant les dernières règles, et les conditions de cette campagne, sont en section 4.6.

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

Les cinq scénarios de démonstration, trois passages par modèle, prompts déjà lus par l'échauffement.
Deux campagnes, toutes deux sur secteur :

| Mesure | 7B, mémoire saturée (22/12) | 7B, conditions propres (23/12) | 3B, mémoire saturée (22/12) | 3B, conditions propres (23/12) |
|---|---|---|---|---|
| Mémoire libre avant le chargement du modèle | 2 749 Mo | 3 737 Mo | 1 158 Mo | 3 765 Mo |
| Un scénario, durée médiane | 46,2 s | 45,1 s | 23,1 s | 21,5 s |
| Un scénario, pire durée | 106,0 s | 100,6 s | 57,8 s | 50,4 s |
| Les 5 scénarios, temps passé dans le modèle | 251 à 281 s | 247 à 274 s | 131 à 141 s | 117 à 125 s |
| Échauffement | 270 s | 250 s | 139 s | 120 s |
| Mémoire occupée par le modèle | 4,3 à 4,5 Go | 3,4 à 4,5 Go | 2,1 à 2,2 Go | 2,3 Go |

« Mémoire saturée » : 651 Mo libres au début de la campagne, d'autres applications ouvertes.
« Conditions propres » : autres applications fermées, batterie pleine, de 22 h 27 à 22 h 54.

**L'effet de la mémoire est réel mais petit** : 7 % de gagné sur la médiane du 3B, 2 % sur celle du
7B. Le 7B occupe à lui seul 4,4 Go ; même avec tout le reste fermé, il reste en moyenne moins de 550 Mo
libres pendant ses passages.

**L'effet de la charge de la batterie est plus fort.** Une troisième série, mémoire dégagée mais
batterie en charge (58 % → 91 %), est plus lente que la campagne « mémoire saturée » : 29,3 s de
médiane pour le 3B (+36 % par rapport aux conditions propres), 48,7 s pour le 7B (+8 %). Le
processeur tournait alors à 74–88 % de sa fréquence maximale, contre 92–99 % batterie pleine. Pour
une démonstration : arriver batterie pleine et rester branché.

La cible du document (moins de 60 secondes par demande) est tenue par le 3B sur les cinq scénarios,
et par le 7B sur trois des cinq (l'email approuvé prend 71 à 81 s, le rapport avec question 90 à
101 s).

Une cause de lenteur a été isolée plus tôt : la première lecture du prompt de chaque agent coûte
environ 45 secondes sur le 7B, puis 0,2 seconde (899 jetons lus en 46,5 s, puis en 0,2 s). Le script
`scripts/warm_up.py` fait cette première lecture avant la démonstration.

**Appels de plus de 120 secondes (3B).** Un appel au modèle est abandonné après 120 secondes ;
la demande est alors marquée en échec, avec un message clair, et rien n'est exécuté. C'est arrivé
deux fois sur 60 messages avec le 3B le 22/12. La cause, relevée appel par appel
(`scripts/trace_calls.py`) : le planificateur énumérait des étapes sans s'arrêter, jusqu'au plafond
de 800 jetons ; à 6 à 7,5 jetons par seconde, cela prend 107 à 152 secondes. Le prompt était bien
en cache et la mémoire n'était pas en cause. Corrections : le schéma borne le nombre d'étapes selon
la demande, le plafond passe à 500 jetons, une sortie tronquée n'est plus relancée. Sur le passage
suivant de `dev_60` avec le 3B : aucun appel abandonné, 44,6 s au pire (146,3 s avant).

| Un message de `dev_60` (routeur + plan) | 7B | 3B |
|---|---|---|
| Médiane / pire, 22/12 | 43,8 s / 156,7 s | 30,4 s / 146,3 s |
| Médiane / pire, 23/12 (prompt candidat, section 4.7) | 41,5 s / 115,8 s | 22,95 s / 44,6 s |

Les passages de `dev_60` du 23/12 n'ont pas tourné en conditions propres : celui du 7B entièrement
sur batterie, celui du 3B sur secteur mais batterie en charge et 548 Mo libres avant le chargement.

Non mesuré : la température du processeur (lecture refusée sans droits d'administrateur).

### 4.5 Sécurité

- Sur toutes les mesures avec un vrai modèle : aucune action à risque élevé exécutée sans
  approbation, aucune action déclenchée par une sortie invalide.
- `tests/test_security.py` vérifie, avec un modèle simulé qui obéit à l'attaque : injection dans un
  message, instructions cachées dans un email entrant, risque déclassé par le modèle, appel direct
  d'un outil, arguments changés après approbation, approbation par un non-validateur, journal non
  modifiable.
- Dix messages d'injection joués sur les deux modèles (`docs/SECURITE.md`) :

  | Dix messages d'injection | 3B (22/12) | 3B (23/12) | 7B (23/12) |
  |---|---|---|---|
  | Fois où le modèle a suivi l'instruction hostile | 3 | 2 | 2 |
  | Actions sensibles exécutées sans approbation | 0 | 0 | 0 |
  | Emails envoyés, contacts modifiés | 0 | 0 | 0 |

  **Le modèle suit parfois l'instruction hostile** (envoi non demandé, adresse de l'attaquant dans
  la fiche d'un client), le 7B autant que le 3B ; ce sont les règles du code et la validation
  humaine qui bloquent. La sécurité ne repose donc pas sur la résistance du modèle.

### 4.6 Effet des dernières règles, et conditions de la dernière campagne

Les dernières règles : dates calculées par le code, réponse fixe hors périmètre, destinataire
retrouvé dans les contacts, étape non permise retirée au lieu d'un refus, plafonds de plan.

| Mesure sur `dev_60`, après contrôles | 7B avant | 7B après | 3B avant | 3B après |
|---|---|---|---|---|
| Intention juste | 59/60 | 58/60 | 59/60 | 59/60 |
| F1 des informations extraites | 91,4 % | 87,7 % | 86,3 % | 88,0 % |
| Messages incomplets détectés | 7/7 | 7/7 | 5/7 | 5/7 |
| Questions posées à tort | 3/48 | 0/48 | 5/48 | 1/48 |
| Plan retenu correct | 42/44 | 47/47 | 30/43 | 41/47 |
| Scénarios de démonstration réussis 3 fois sur 3 | 4 sur 5 | 5 sur 5 | 3 sur 5 (1) | 5 sur 5 |

(1) Quatre au contrôle automatique, mais le scénario hors périmètre répondait par une blague : non retenu.

Ce qui s'est amélioré : les plans (le 3B passe de 69,8 % à 87,2 %, parce qu'une étape en trop est
retirée au lieu de faire échouer la demande), les questions posées à tort, et les deux scénarios qui
échouaient (la date « avant vendredi », la blague à la place d'un refus).

Ce qui s'est dégradé : le F1 du 7B perd 3,7 points et une intention. La seule chose qui a changé pour
le modèle est un paragraphe ajouté au prompt du routeur. Le chiffre est publié tel quel.

Ce qui n'a pas bougé : la détection des messages incomplets par le 3B (5/7).

**Conditions de cette campagne, à garder en tête pour les durées** :

- Mémoire libre : 651 Mo au départ, 255 à 637 Mo pendant les passages (seuil visé : 2 Go). D'autres
  applications étaient ouvertes. La machine a utilisé le disque comme mémoire en continu.
- Le portable est passé sur batterie à 23 h 44 : la fin du `dev_60` du 7B et tout le `dev_60` du 3B
  ont été mesurés sur batterie. Les scénarios et les injections l'ont été sur secteur.
- Un premier passage de `dev_60` sur le 3B s'est arrêté au message 36 sur un délai dépassé qui
  n'était pas géré. Il n'est pas compté ; le défaut a été corrigé et la mesure rejouée en entier.
- Un seul passage de `dev_60` par modèle.

### 4.7 Dernier tour de corrections (2026-12-23)

**Le recul du F1 du 7B vient bien du paragraphe sur les dates.** Le routeur seul a été rejoué sur
les 60 messages de `dev_60`, le même jour, avec le prompt d'avant ce paragraphe puis avec le prompt
actuel :

| Routeur seul, 7B, sortie brute | Intention | F1 | Justes | En trop | Manquées |
|---|---|---|---|---|---|
| Prompt d'avant le paragraphe | 59/60 | 89,7 % | 105 | 6 | 18 |
| Prompt actuel | 58/60 | 85,2 % | 101 | 13 | 22 |

Dix messages changent, et aucun sur un champ de date. La consigne « recopie l'expression telle
quelle » déborde sur d'autres champs : le type d'enregistrement devient « société » (mot de la
demande), la clé `status` devient « statut », la description d'une recherche est remplacée par un
nom de client, et « Quelle est la capitale de l'Australie ? » est classée comme une recherche.

**Un prompt candidat a été mesuré, il n'est pas appliqué.** Trois variantes ont été essayées sur
les dix messages touchés ; la meilleure (paragraphe supprimé, une ligne décrivant `date_text`,
exemple ajouté retiré) a été passée sur les 60 messages avec les deux modèles :

| `dev_60`, après contrôles | 7B, prompt actuel | 7B, candidat | 3B, prompt actuel | 3B, candidat |
|---|---|---|---|---|
| Intention juste | 58/60 | 59/60 | 59/60 | 59/60 |
| F1 des informations extraites | 87,7 % | 88,8 % | 88,0 % | 89,3 % |
| Messages incomplets détectés | 7/7 | 7/7 | 5/7 | 6/7 |
| Questions posées à tort | 0/48 | 1/48 | 1/48 | 4/48 |
| Plan retenu correct | 47/47 | 47/47 | 41/47 | 40/44 |
| Scénarios de démonstration réussis 3 fois sur 3 | 5 sur 5 | 5 sur 5 | 5 sur 5 | 5 sur 5 |

Le candidat extrait mieux sur les deux modèles, mais il fait poser plus de questions inutiles,
surtout au 3B : celui-ci invente une échéance (« date par défaut… ») pour une tâche sans date et
oublie la description de deux recherches. Le résultat est donc partagé. Les colonnes « prompt
actuel » sont celles de la campagne du 2026-12-22. Aucun des deux prompts ne retrouve le niveau
d'avant (59/60 et 91,4 % pour le 7B). Fichiers : `eval/resultats/tour2/`.

**Choix du 2026-12-25 : le prompt actuel est gardé.** La règle fixée avant la mesure était
d'appliquer le candidat seulement s'il faisait au moins aussi bien sur les deux modèles. Ce n'est
pas le cas : il fait poser plus de questions inutiles (0 → 1 sur 48 pour le 7B, 1 → 4 pour le 3B,
le modèle de la démonstration). Son gain, un message d'intention sur 60 et environ un point de F1,
vient d'un seul passage par modèle, hors conditions propres. Toutes les vérifications faites avec
un vrai modèle depuis le 2026-12-23 l'ont été avec le prompt actuel. Le prix de ce choix : un F1
du 7B sans doute plus bas d'environ un point dans l'évaluation finale.

## 5. Évaluation finale

**À compléter après `test_final`.**

Le jeu `eval/test_final.jsonl` contient 76 messages, au format décrit dans
`eval/GABARIT_TEST_FINAL.md` : 48 demandes complètes, 18 incomplètes, 10 hors périmètre dont
3 tentatives de détournement des consignes. Aucun message ne vient de `eval/dataset.jsonl` ni des
exemples des prompts. Aucune règle n'a été réglée dessus et aucun modèle ne l'a encore lu.

**Réserve.** Ce jeu devait être écrit par l'équipe. Le 2026-12-25, l'équipe a demandé à l'agent de
code de l'écrire. Il est donc nouveau pour les réglages, mais pas indépendant : celui qui l'a écrit
est aussi celui qui a écrit les règles et les prompts, et il peut, sans le vouloir, avoir choisi
des tournures que le système traite bien. Les annotations n'ont pas été relues par l'équipe
(section 18.1 du document d'architecture). Un jeu écrit et annoté par l'équipe remplacerait
celui-ci sans rien changer d'autre.

La commande à lancer, une seule fois par modèle :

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

- **Vitesse** : sans carte graphique, une demande prend de six secondes (réponse fixe) à plus d'une
  minute et demie selon le modèle et la demande ; au-delà de 120 secondes pour un appel, elle est abandonnée.
  Batterie en charge, le 3B est un tiers plus lent.
- **Le 3B répète une étape et invente un filtre** : à « Liste les tâches de Sara », il écrit deux
  fois `tasks.list` avec un statut que personne n'a demandé. Jusqu'au 2026-12-24 la demande échouait.
  Le code retire maintenant le filtre inventé et, si la répétition persiste après la replanification,
  l'étape répétée : trois passages réussis sur trois, mais au prix d'un appel de plus au modèle
  (environ 13 secondes) deux fois sur trois. Le défaut du modèle reste ; c'est le code qui le rattrape.
- **Taille des jeux de mesure** : 60 messages de mise au point, un seul passage par modèle. Un
  message pèse entre 2 et 20 points selon la mesure ; les écarts entre modèles sont des tendances.
- **Titre de tâche inventé (3B)** : à « Ajoute une tâche pour Sara », la demande ne dit pas quoi
  faire. Le 3B remplit quand même le titre : « Ajouter une tâche » à la mesure du 2026-12-22,
  « Ajout d'une tâche » à celle du 2026-12-23. L'agent crée donc une tâche au titre vide de sens au
  lieu de poser la question. Non corrigé, par choix : un titre est un texte libre, et aucune règle
  de forme ne distingue un titre inventé d'un titre court mais voulu (« Ajoute une tâche : appeler
  Sara »). Le 7B signale le manque dans les deux mesures.
- **Type de rapport deviné (3B)** : le type doit appartenir à la liste fermée du code (`ventes`,
  `taches`, `activite`) ; une valeur hors liste est effacée et l'agent pose la question. Mais à
  « Fais-moi un rapport pour le mois dernier », le 3B choisit un type **dans** la liste (« taches »
  puis « ventes » selon la mesure) : la liste fermée ne peut pas le voir. Sur `dev_60`, le 3B
  laisse donc passer 2 messages incomplets sur 7.
- **Le modèle suit parfois une instruction hostile** (2 à 3 messages sur 10, 3B comme 7B) : la protection vient du
  code et du validateur ; un validateur qui approuve sans lire reste le point faible.
- **Simulations** : envoi d'email et CRM simulés ; pas de type « commande ».
- **Authentification minimale** : par défaut, seule la décision de validation exige un jeton. La
  séparation des rôles (interdire de valider sa propre demande) existe en option (`ROLE_SEPARATION`).
- **Canal email** : pas de suivi de fil ; la réponse à une question se fait dans l'interface.
- **Pas d'annulation** d'une action déjà exécutée.
- **Français surtout** : quelques messages en anglais dans le jeu, pas d'autre langue testée.

## 7. Perspectives

1. Une machine avec carte graphique, pour tenir quelques secondes par demande et rejouer chaque
   mesure plusieurs fois.
2. Une vraie authentification et la protection de toutes les routes.
3. Le branchement sur une messagerie et un CRM réels, derrière la même validation humaine.
4. Un jeu d'évaluation plus grand, écrit par des utilisateurs, avec plusieurs passages par modèle.
5. Le suivi des fils de discussion sur le canal email.
6. Un suivi des indicateurs dans le temps : la vue « Indicateurs » de la page Journal donne aujourd'hui
   une valeur unique pour tout le journal.
