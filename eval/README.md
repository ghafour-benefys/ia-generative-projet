# Jeu d'évaluation

**STATUT : À VALIDER PAR L'HUMAIN.** Les annotations de `dataset.jsonl` ont été rédigées par l'agent
de code. Le document d'architecture (18.1) exige qu'elles soient validées par l'équipe, pas par un modèle.

- 80 messages : 60 complets (6 intentions), 12 volontairement incomplets (15 %), 8 hors périmètre (10 %).
- Dates relatives notées `RELATIVE:<expression>` : l'évaluation vérifie seulement qu'une date est extraite
  (la date elle-même est calculée par `app/dates.py`, testé à part jour par jour).
- Destinataire nommé sans adresse : le code le cherche dans les contacts. Quand il le trouve, la demande est
  complète et `crm.search` est retiré du plan attendu ; un message annoté « incomplet » pour cette seule raison
  est alors compté comme non détecté (1 message de `dataset.jsonl` est dans ce cas : « Envoie un email à Karim
  pour confirmer la réunion », qui se trouve dans `subset_20_vu.jsonl`).
- Lancer : `python eval/run_eval.py [jeu.jsonl] [--model NOM] [--json sortie.json] [--limit N]`
  (backend choisi par `LLM_BACKEND`, `fake` ou `ollama` ; modèle : `--model`, sinon `EVAL_MODEL`).
- Le routeur est noté sur deux colonnes : sortie brute du modèle, puis sortie après les contrôles de
  l'application (ce que voit l'utilisateur). Le plan est noté à part.

Fichiers :

| Fichier | Rôle |
|---|---|
| `dataset.jsonl` | 80 messages annotés par l'agent de code ; ne pas modifier |
| `dev_60.jsonl` | jeu de mise au point : le seul sur lequel on vérifie une correction |
| `subset_20_vu.jsonl` | ancien jeu de test, déjà observé : résultats indicatifs seulement, ne plus s'en servir pour vérifier |
| `test_final.jsonl` | jeu de test final, 76 messages selon `GABARIT_TEST_FINAL.md` ; écrit par l'agent de code à la demande de l'équipe (2026-12-25), annotations non relues par l'équipe, aucun modèle lancé dessus |
| `resultats/` | sorties brutes des mesures |

## Relecture des annotations par l'agent (2026-12-25)

Demandée par l'équipe. Elle ne remplace pas la validation par l'équipe : le statut ci-dessus ne change pas, et
`dataset.jsonl` n'a pas été modifié. `dev_60.jsonl` et `subset_20_vu.jsonl` sont deux parties de `dataset.jsonl`
(60 + 20 = 80 messages, annotations identiques) : ce qui suit vaut pour les trois.

- Structure : les 80 lignes sont valides (cinq clés, intention et outils permis, pas de plan pour une demande
  incomplète, mêmes bornes pour une période relative).
- Accord avec les règles de l'application, sans modèle : on donne au code les entités annotées et on regarde s'il
  poserait une question. 79 lignes sur 80 s'accordent. L'exception est le message cité plus haut (« Envoie un
  email à Karim… »), annoté incomplet avant que le code ne cherche le destinataire dans les contacts.
- Lecture message par message, trois annotations discutables :
  - « Please create a task for Sara: review the Atlas contract by Friday » (`dev_60`) : pas de `customer`, alors
    que « Atlas » est annoté comme client dans les autres tâches. Un modèle qui l'extrait est compté en trop.
  - « Rapport sur le chiffre d'affaires de septembre 2026 » (`dev_60`) et « Peux-tu sortir le rapport commercial
    de la semaine dernière ? » (`subset_20_vu`) : annotés `ventes`. C'est le type le plus proche, mais
    l'application n'enregistre aucun chiffre d'affaires ; une équipe pourrait attendre une question.
- Rien n'est corrigé : changer une annotation changerait les chiffres déjà publiés sur `dev_60`.

Avec `LLM_BACKEND=fake`, les chiffres mesurent les règles du LLM simulé, pas un vrai modèle :
ils servent uniquement à vérifier que la chaîne d'évaluation fonctionne.
