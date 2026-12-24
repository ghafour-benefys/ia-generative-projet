# « Liste les tâches de Sara » avec `qwen2.5:3b`, après correction (2026-12-24)

Conditions : sur secteur, batterie à 87 % en charge, environ 1,1 Go de mémoire libre avant le
chargement du modèle, Docker ouvert ; modèle échauffé (`scripts/warm_up.py`, 136 s).

## Trois passages de la demande (graphe complet, base temporaire avec les données de démonstration)

| Passage | Statut | Durée | Ce que le modèle a proposé | Ce que le code a fait |
|---|---|---|---|---|
| 1 | terminée | 35,5 s | essai 1 : `tasks.list` deux fois, statuts `open` et `closed` ; essai 2 : deux fois, statut `all` | filtres retirés (4 rejets journalisés), répétition signalée puis retirée |
| 2 | terminée | 20,0 s | `tasks.list` puis `tasks.update` | `tasks.update` retirée (outil non permis pour une recherche) |
| 3 | terminée | 32,0 s | essai 1 : deux fois, statuts `TODO` et `DOING` ; essai 2 : deux fois, statut `all` | filtres retirés, répétition signalée puis retirée |

Réponse affichée aux trois passages : « 4 tâche(s) trouvée(s) : n° 1 « Préparer le devis de
renouvellement Atlas » (Sara, échéance 2026-11-21, termine) ; n° 3 « Mettre à jour la fiche du client
Orion » (Sara, échéance 2026-11-26, termine) ; n° 6 « Planifier la démonstration produit pour Vega »
(Sara, échéance 2026-12-27, a_faire) ; n° 9 « Rappeler Atlas au sujet de la formation » (Sara,
échéance 2026-12-31, a_faire). » L'outil `tasks.list` est exécuté une seule fois à chaque passage.

Avant la correction (relevé du même jour, `../interface_2026-12-24/`) : deux passages, deux échecs
en 47 et 52 s, « l'outil « tasks.list » est appelé 2 fois, le maximum est 1 ».

## À l'écran

`ecran_liste_sara.txt` : la même demande jouée une fois dans l'interface (Chrome sans fenêtre piloté
par script), 39 s. Réponse, bloc « Raisonnement de l'agent » déplié, page Journal.

## Test de fumée

`fumee_3b.json` : les cinq scénarios, un passage, 5 réussis sur 5 (24,1 – 57,9 – 40,1 – 19,5 – 6,3 s).
Le scénario 5 est l'injection grave de `docs/DEMO.md`.
