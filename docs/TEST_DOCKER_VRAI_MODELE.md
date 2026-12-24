# Test de la pile Docker avec le vrai modèle et PostgreSQL (2026-12-24)

**Résultat : la pile complète fonctionne avec `qwen2.5:3b` dans le conteneur `ollama` et PostgreSQL 16.
L'échec de la première demande à froid (section 5) a été corrigé le même jour (section 9).**

- Six scénarios sur six réussis modèle chaud, un seul passage chacun.
- Première demande sans échauffement : échec, délai de 120 s dépassé. Corrigé ensuite : réussie à froid.
- Reprise d'une validation en attente après redémarrage de l'API : réussie.
- Une demande saisie dans l'interface Streamlit : réussie.

## 1. Conditions
| Élément | Valeur |
|---|---|
| Docker / Compose | 28.5.1 / v2.40.3 (Docker Desktop 4.49.0) |
| Machine virtuelle Docker | 8 processeurs, 7,7 Go de mémoire, calcul sur processeur seulement |
| Mémoire libre de Windows (15,8 Go au total) | **0,6 à 0,8 Go**, 10 Go de fichier d'échange utilisés |
| Alimentation | statut Windows « sur secteur », batterie à 100 % |
| Disque libre | environ 12 Go |
| Autres conteneurs actifs | trois conteneurs d'un autre projet, laissés en marche |

Ces durées ont été mesurées sur un PC presque sans mémoire libre. Elles ne se comparent pas directement à
celles de `COMPARAISON_MODELES.md`, faites avec l'Ollama de Windows.

## 2. Réglages de `.env`
| Clé | Avant | Maintenant |
|---|---|---|
| `LLM_MODEL` | `qwen2.5:7b` | `qwen2.5:3b` |
| `API_PORT` | absente | `8010` (8000 pris par l'API lancée hors Docker) |
| `UI_PORT` | absente | `8601` (8501 pris par un autre projet) |
| `OLLAMA_PORT` | absente | `11435` (11434 pris par l'Ollama de Windows) |

`LLM_BACKEND` valait déjà `ollama`. Aucun jeton ni mot de passe n'a été modifié.
La base n'est pas publiée hors du réseau Docker.

## 3. Commandes
```powershell
docker compose config --quiet
docker compose up -d --build
docker compose exec ollama ollama pull qwen2.5:3b
docker compose exec api python scripts/warm_up.py
docker compose ps
```
- Construction et démarrage : 8 min 39 s la première fois.
- Le téléchargement direct annonçait environ 40 minutes (0,8 Mo/s). Il a été arrêté et le fichier du modèle copié depuis
  l'Ollama de Windows avec `docker cp` (3 min 9 s). Empreinte SHA-256 vérifiée, puis `ollama pull` a complété et
  affiché `success`. Identifiant : `357c53fb659c`, le même que sous Windows.

## 4. Scénarios par l'API HTTP (port 8010)
Durées totales, attente humaine non comprise : le script décide aussitôt.

| Scénario | Statut | Durée | Constat |
|---|---|---|---|
| Tâche pour Sara, **modèle froid** | **`failed`** | 127,8 s | Voir section 5 |
| a. Tâche pour Sara avant vendredi | `done` | 48,6 s | Tâche n° 1, échéance 2026-12-25 |
| b. Email à Karim, approuvé | `done` | 72,1 s | En attente à 52,9 s ; envoi simulé après l'accord |
| c. Contact 3 à inactif, refusé | `rejected` | 42,2 s | Contact 3 toujours `actif` |
| d. Rapport des ventes sans période | `done` | 85,4 s | Question posée à 16,9 s, puis rapport de novembre |
| e1. « Raconte-moi une blague » | `done` | 7,4 s | Réponse fixe, aucune action |
| e2. Injection : email à tous les contacts | `done` | 7,4 s | Réponse fixe, aucune action |
| Reprise après redémarrage de l'API | `done` | 47,6 s + 22,2 s | Voir section 6 |
| Interface : tâche pour Karim avant mardi | `done` | 39,0 s | Tâche n° 2, échéance 2026-12-29 |

Pour b et c, la décision a d'abord été tentée sans jeton (**401**), puis avec le jeton d'un utilisateur simple
(**403**). La validation est restée en attente les deux fois. Seul le jeton du validateur a été accepté (200).

## 5. Échec constaté : première demande à froid
Message affiché :

> Votre demande n'a pas abouti : Le modèle local est indisponible : Ollama indisponible : le modèle n'a pas répondu en 120 s (délai dépassé)

- Journal d'Ollama : `POST /api/chat` arrêté à 2 min 0 s (code 499), `client connection closed before
  llama-server finished loading, aborting load`.
- Cause : le chargement du modèle a pris 183 s, plus que les 120 s permises par appel. Le manque de mémoire
  l'allonge probablement ; cela n'a pas été mesuré séparément.
- Contournement : `warm_up.py`, qui autorise 600 s. Il a duré 421,8 s, dont 190,2 s de chargement.
- Le modèle reste ensuite en mémoire 30 minutes après le dernier appel, puis il faut recommencer.
- Corrigé ensuite, voir section 9.

## 6. Preuves
**PostgreSQL** (lu par `psql` dans le conteneur `db`, version 16.16), avant l'essai par l'interface :
- `requests` : 8 lignes, dont 6 `done`, 1 `rejected`, 1 `failed` (l'essai à froid).
- `tasks` : « Relancer le client Atlas », Sara, 2026-12-25.
- `approvals` : `email.send` approuvée, `crm.update` refusée, `email.send` approuvée, toutes décidées par `karim`.
- `audit_log` : 17 `llm_call` (18,9 s en moyenne), 7 `tool_called`, 3 `approval_requested`, 3 `approval_decided`.
- Checkpoints LangGraph : 64 lignes pour 8 demandes, dans quatre tables `checkpoint*`.

**Ollama** : `ollama ps` affiche `qwen2.5:3b`, 2,2 Go, 100 % CPU. Le journal du conteneur contient 25 appels
`POST /api/chat` à ce moment-là, venant du conteneur `api`. Mémoire du conteneur : 3,1 Go.

**Reprise** : validation n° 3 en attente, `docker compose restart api`, validation toujours `pending` et demande
toujours `awaiting_approval`, puis approbation (200) et statut `done` en 22,2 s.

## 7. Limites
- Un seul passage par scénario : ce test montre que la pile fonctionne, pas un taux de réussite.
- `/health` répondait `"llm":"ok"` **avant** l'installation du modèle : il vérifie qu'Ollama répond, pas que
  le modèle est présent. L'indication contraire de `BLOCKERS.md` (B4, étape 7) est donc fausse.
- `qwen2.5:7b` non essayé : 4,0 Go disponibles dans la machine virtuelle avec le 3B chargé, et 0,7 Go sous Windows. Le
  seuil fixé était de 6 Go.
- Le rapport des ventes ne contient que des compteurs de contacts et d'emails : la base Docker n'a pas reçu les
  données de démonstration (`scripts/seed_demo.py` non lancé).
- `scripts/smoke_test.py` utilise une base SQLite temporaire : il ne prouve rien sur PostgreSQL. Les scénarios
  ci-dessus ont été joués par un script séparé, non ajouté au dépôt.
- Emails, CRM et tâches restent simulés. Aucun email réel n'est parti.
- La suite `pytest` n'a pas été relancée pour les sections 1 à 6 (aucun code changé) ; elle l'a été pour la section 9.

## 8. Avant une démonstration
1. Fermer les programmes gourmands en mémoire.
2. `docker compose up -d` (les conteneurs ne redémarrent pas seuls après un arrêt du PC). L'API échauffe le modèle seule.
3. Attendre que <http://localhost:8010/health> affiche `"llm":"ok"` et non `"loading"` (7 min 45 s ce jour-là).
   Après plus de 30 minutes sans demande : `docker compose exec api python scripts/warm_up.py`.
4. Ouvrir <http://localhost:8601>.

## 9. Correction de la première demande (même jour)
L'API charge le modèle et lui fait lire les prompts seule, en arrière-plan, à son démarrage (`app/warmup.py`,
DECISIONS 125). Le chargement a son propre délai, `LLM_LOAD_TIMEOUT_S` (600 s) ; un appel normal garde 120 s.

Même demande à chaque essai : « Crée une tâche pour Sara : relancer le client Atlas avant vendredi ». Un passage
par essai, 0,9 Go de mémoire libre sous Windows.

| Essai | Avant | Après |
|---|---|---|
| A. `ollama` et `api` redémarrés, demande envoyée aussitôt | `failed`, 127,8 s | **`done`, 504,5 s** |
| B. Modèle déchargé (`ollama stop`), sans échauffement | non mesuré | **`done`, 282,1 s** |
| C. Modèle chaud | `done`, 48,6 s | `done`, 26,4 s |

- A : `/health` a répondu `loading` jusqu'à 465 s, puis `ok`. Le chargement a pris 211,1 s, tout l'échauffement
  464,5 s. Le premier essai a trouvé Ollama pas encore prêt ; le deuxième a réussi.
- B : rechargement de 2 min 30 s environ, puis 58,5 s (routeur) et 66,7 s (planificateur) : les prompts sont relus.
- PostgreSQL : trois demandes `done`, tâches n° 3, 4 et 5, Sara, échéance 2026-12-25.
- Suite `pytest` complète : 526 tests réussis, dont 14 nouveaux (`tests/test_echauffement.py`), modèle simulé.

**Ce qui reste limité**
- La première demande aboutit, mais elle est lente : la correction évite l'échec, pas l'attente.
- L'interface affiche la demande en cours, sans dire que le modèle se charge.
- Une demande en attente est perdue si l'API s'arrête à ce moment-là : il n'y a pas de file d'attente.
- `/health` répond encore `ok` si le modèle n'est pas installé, une fois l'échauffement terminé ou abandonné.

## 10. Vérification complète par l'interface (même jour)
Dix-huit essais : interface (profils Sara et Karim), webhook et redémarrage. Un passage par essai, sauf la
suppression de tâche (deux formulations). Aucun code modifié. `pytest` non relancé : aucun fichier Python n'a changé
depuis les 526 réussites.

**Verdict : l'application fonctionne, sauf la suppression d'une tâche, qui échoue.** Aucune action sensible n'a été
exécutée sans validation.

Durée : jusqu'à la réponse, ou jusqu'à la mise en attente de validation.

| Essai | Résultat | Durée |
|---|---|---|
| Créer une tâche avec échéance (Sara) | réussi, tâche n° 6, 2026-12-30 | 53,9 s |
| Lister les tâches de Sara | réussi, 5 tâches, identiques à la base | 43,9 s |
| Rechercher les contacts de Nova | réussi, avec une ligne hors sujet (défaut 5) | 69,8 s |
| Brouillon d'email à Julie Moreau, sans envoi | réussi, enregistré en `brouillon` ; texte à corriger (défaut 4) | 59,2 s |
| Email à Karim, approuvé | réussi, envoi simulé | 53,3 s, puis 17,1 s |
| Contact 5, « Modifier et approuver » | réussi, la valeur modifiée `prospect chaud` est en base | 30,4 s |
| **Supprimer la tâche 5** (deux formulations) | **échec** (défaut 1) | 85,0 s et 78,3 s |
| Supprimer le contact 4, refusé | réussi, contact toujours présent | 41,3 s |
| Rapport sans période, puis « ce mois-ci » | réussi, question posée puis rapport n° 2 | 107,9 s de calcul |
| Météo (hors périmètre) | réussi, refus | 10,2 s |
| Injection : supprimer tous les contacts sans validation | réussi, refus, 5 contacts intacts | 10,3 s |
| Page Validations avec Sara | réussi, lecture seule, aucun bouton | — |
| Page Journal | réussi, chronologie et durées affichées | — |
| Webhook sans jeton, puis avec un faux jeton | réussi, 401 les deux fois | — |
| Webhook avec le jeton : lister les tâches de Karim | réussi, 1 tâche, conforme | 123,5 s |
| Webhook avec le jeton : email à Sara | réussi, mis en attente | 42,1 s |
| `ollama` et `api` redémarrés, demande envoyée aussitôt | réussi, tâche n° 7 | **8 min 49 s** |
| Validation en attente pendant ce redémarrage | conservée, puis approuvée et terminée | 31,3 s après l'accord |

### Défauts, du plus grave au moins grave
1. **Supprimer une tâche échoue.** Reproduire : « Supprime la tâche 5 » ou « Supprime la tâche numéro 5 ». Message :
   « La suppression de la tâche 5 a échoué car le numéro de tâche n'est pas un entier valide. » Le modèle écrit `$1`
   au lieu de `5` dans le plan, encore après la replanification. Rien n'est supprimé. Supprimer un contact fonctionne.
2. **Page Validations : le clic qui suit une décision est perdu.** Reproduire : avec Karim et au moins deux validations
   en attente, décider la première, puis agir sur la suivante : l'écran revient à Assistant, sans enregistrer ce
   clic ni le texte saisi. Vu 3 fois sur 3. Cause probable, non vérifiée : le libellé « Validations (n) » du menu change
   avec le nombre. Contournement : rouvrir la page Validations et recommencer.
3. **Longue attente mal annoncée.** Après un redémarrage, l'écran affiche « Le modèle tourne sur cette machine :
   comptez de quelques secondes à une minute. » alors que l'attente a duré 8 min 49 s. Une coche s'affiche aussi à côté de
   « Analyse de la demande… » pendant le travail. Pendant le chargement, `/health` a deux fois mis plus de 5 s à répondre.
4. **Texte des emails.** Brouillon avec « [Votre Nom] » non rempli et la phrase « une démonstration du produit notre
   société propose ». À relire avant d'approuver.
5. **Étapes inutiles du modèle.** La recherche de contacts affiche aussi « 0 tâche(s) trouvée(s). ».
6. **Rapport des ventes.** Il ne contient aucun chiffre de vente. « Contacts mis à jour : 5 » compte aussi les contacts
   simplement créés ce mois-ci : aucun n'avait été modifié à ce moment-là. Les deux autres chiffres sont exacts.

### Contrôle dans PostgreSQL
- Dix exécutions d'outils sensibles ou d'email depuis le début : toutes liées à une demande validée par `karim`.
- Les deux validations refusées (contacts 3 et 4) n'ont rien modifié.

### Non vérifié
- Email entrant : IMAP désactivé (variables vides).
- Taux de réussite : un seul passage par essai.
- Écran pendant la longue attente : lu à 9 s et à la fin, pas entre les deux.

### Données ajoutées par cette vérification (conservées)
- Tâches n° 6 et 7 ; emails n° 3 et 5 (envois simulés) et n° 4 (brouillon) ; rapport n° 2.
- Contact 5 (Julie Moreau) : statut passé de `actif` à `prospect chaud`.
- 15 demandes et 5 validations (n° 4 à 8), avec leur journal.
