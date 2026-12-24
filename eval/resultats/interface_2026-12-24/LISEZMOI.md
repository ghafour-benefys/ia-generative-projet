# Relevé de l'écran, 2026-12-24

Ce que l'interface a affiché, scénario par scénario, avec `qwen2.5:3b` (Ollama, modèle échauffé).
Le texte est celui de la page, lu dans un navigateur Chrome sans fenêtre piloté par script
(Playwright, installé hors du projet). Une ligne `--- …` annonce chaque étape ; « étapes vues » est la
suite des libellés de l'encadré de progression, suivie du temps écoulé à l'écran.

| Fichier | Contenu | Heure |
|---|---|---|
| `scenario_1.txt` | Scénario 1 | 1 h 21 |
| `scenarios_3_4_5_et_liste.txt` | Scénarios 3 et 4, ancienne blague, nouvelle injection trois fois, « Liste les tâches de Sara ». Le scénario 2 y figure aussi, mais arrêté à la question : le script n'a pas envoyé la réponse. | 1 h 23 – 1 h 27 |
| `scenario_2_et_liste_apres_corrections.txt` | Scénario 2 complet et « Liste les tâches de Sara », rejoués après les corrections d'affichage (commit « défauts relevés à l'écran »). | 1 h 31 – 1 h 33 |

Conditions : sur secteur, batterie 100 %, 660 Mo de mémoire libre à 1 h 37 (Docker, WSL et un autre
navigateur ouverts). Les durées sont donc plus longues que celles de `docs/DEMO.md` section 4.
Dans le premier fichier et le deuxième, la page Journal est celle d'avant les corrections (durée
« — » affichée pour un événement sans durée, motif d'un refus répété).
