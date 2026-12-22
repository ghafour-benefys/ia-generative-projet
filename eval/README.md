# Jeu d'évaluation

**STATUT : À VALIDER PAR L'HUMAIN.** Les annotations de `dataset.jsonl` ont été rédigées par l'agent
de code. Le document d'architecture (18.1) exige qu'elles soient validées par l'équipe, pas par un modèle.

- 80 messages : 60 complets (6 intentions), 12 volontairement incomplets (15 %), 8 hors périmètre (10 %).
- Dates relatives notées `RELATIVE:<expression>` : l'évaluation vérifie seulement qu'une date est extraite
  (la date elle-même est calculée par `app/dates.py`, testé à part jour par jour).
- Destinataire nommé sans adresse : le code le cherche dans les contacts. Quand il le trouve, la demande est
  complète et `crm.search` est retiré du plan attendu ; un message annoté « incomplet » pour cette seule raison
  est alors compté comme non détecté (2 messages de `dataset.jsonl` sont dans ce cas).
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
| `test_final.jsonl` | jeu de test final, à écrire par l'équipe selon `GABARIT_TEST_FINAL.md` ; absent pour l'instant |
| `resultats/` | sorties brutes des mesures |

Avec `LLM_BACKEND=fake`, les chiffres mesurent les règles du LLM simulé, pas un vrai modèle :
ils servent uniquement à vérifier que la chaîne d'évaluation fonctionne.
