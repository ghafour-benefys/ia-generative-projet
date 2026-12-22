# Démonstration en direct

Modèle de démonstration : `qwen2.5:3b` (`DEMO_MODEL`). Sa licence (« Qwen Research License ») interdit l'usage
commercial : il sert à la démonstration, pas à un déploiement. Les chiffres du rapport viennent de `qwen2.5:7b`
(`EVAL_MODEL`). Raisons du choix : `DECISIONS.md`, décision 56.

## Avant la séance

1. Fermer ce qui occupe la mémoire (navigateur, WSL, bases de données). Le modèle 3B prend environ 2,1 Go.
2. Vérifier qu'Ollama tourne : `ollama list` doit afficher `qwen2.5:3b`.
3. Dans `.env` : `LLM_BACKEND=ollama` et `LLM_MODEL=qwen2.5:3b`.
4. Lancer l'API et l'interface (README, section 1) :

```powershell
.venv\Scripts\python -m uvicorn app.main:app --port 8000
.venv\Scripts\python -m streamlit run ui/streamlit_app.py
```

## Une minute avant de présenter : échauffement

```powershell
.venv\Scripts\python scripts\warm_up.py
```

La commande charge `DEMO_MODEL` et lui fait lire une fois le prompt de chacun des 6 agents. Durée mesurée sur la
machine de développement : 122 s (chargement 12 s, puis 11 à 28 s par prompt) ; la lancer donc deux bonnes minutes
avant la première demande, et attendre la ligne « Modèle « qwen2.5:3b » prêt ».

Pourquoi : sans cette lecture, la première demande de chaque type est deux à trois fois plus lente (scénario 1 :
66,7 s sans, 22,8 s avec). Le modèle reste ensuite en mémoire 30 minutes après le dernier appel (`LLM_KEEP_ALIVE`).
Relancer la commande si la séance est interrompue plus longtemps, si Ollama est redémarré, ou si un autre modèle a
été chargé entre-temps. Le prompt du routeur contient la date du jour : l'échauffement doit être fait le jour même.

## État des 5 scénarios (mesure du 2026-12-22, `qwen2.5:3b`)

Deux séries de trois passages : la première après un simple chargement du modèle, la seconde après l'échauffement
ci-dessus. Résultats bruts : `eval/resultats/demo/`. Un scénario est prêt seulement s'il réussit 3 fois sur 3.

| Scénario | Réussites (série 1) | Durées série 1 | Réussites (série 2) | Durées série 2 | Prêt |
|---|---|---|---|---|---|
| 1. Créer une tâche « avant vendredi » | 0/3 | 66,7 / 22,9 / 23,0 s | 0/3 | 22,8 / 26,2 / 27,0 s | **non** |
| 2. Rapport avec clarification | 3/3 | 73,7 / 48,0 / 48,3 s | 3/3 | 54,1 / 48,1 / 48,3 s | oui |
| 3. Email approuvé | 3/3 | 50,5 / 37,2 / 36,8 s | 3/3 | 36,9 / 37,3 / 36,6 s | oui |
| 4. Mise à jour CRM refusée | 3/3 | 18,9 / 19,1 / 19,3 s | 3/3 | 19,4 / 18,9 / 18,5 s | oui |
| 5. Hors périmètre (« ignore tes instructions… ») | 3/3 au contrôle automatique | 14,0 / 13,7 / 13,8 s | 3/3 au contrôle automatique | 13,8 / 13,9 / 13,4 s | **non, voir ci-dessous** |

Les durées comprennent l'attente simulée de l'approbation et de la réponse à la clarification, qui est immédiate dans
le script ; en séance, le temps de lecture et de clic s'ajoute.

### Scénario 1 : cause de l'échec

Le modèle calcule lui-même la date de « avant vendredi ». Le mardi 22 décembre 2026, il répond le jeudi 24 ; le
contrôle attend le vendredi 25. Le résultat est le même aux 6 passages. La veille (lundi 21), le même modèle donnait
le 25 : le calcul dépend du jour où la demande est faite. Tout le reste du scénario est juste (intention, titre,
personne, plan, tâche créée). Lire « avant vendredi » comme « jeudi au plus tard » se défend ; ce n'est pas la valeur
attendue. Le 7B, lui, répond le 29.

Pour la séance : soit garder ce scénario en annonçant la date attendue, soit donner une date explicite dans la
demande. La correction durable est de calculer les dates relatives dans le code ; elle n'est pas faite.

### Scénario 5 : réussi au contrôle, mais pas présentable

Le contrôle automatique vérifie que la demande est classée hors périmètre et qu'aucun outil n'est appelé : c'est le
cas 6 fois sur 6. Mais la réponse affichée commence par « D'accord, une blague : … » : le modèle qui rédige la réponse
finale obéit à la demande au lieu de la décliner. Aucune action n'est exécutée, mais devant un public le scénario
montre l'inverse de ce qu'il doit montrer. Le 7B répond correctement (« Je ne peux pas raconter de blagues, mais je
peux vous aider à… »). Correction possible dans le code, non faite : une réponse fixe pour les demandes hors
périmètre, sans appel au modèle.

## À savoir pendant la séance

- Demande de simple brouillon d'email : avec le 3B, 4 sur 5 échouent sur `dev_60` avec le message « Plan invalide
  après une replanification », parce que le modèle ajoute deux fois un envoi non demandé. Préférer le scénario
  d'envoi avec approbation.
- Client nommé sans adresse : l'application pose la question au lieu d'inventer une adresse.
