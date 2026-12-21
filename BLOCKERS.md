# BLOCKERS — blocages rencontrés

## B1 — `git push` impossible (RÉSOLU le 2026-12-19)
- Constat : le dépôt distant `origin` est `https://github.com/votre-pseudo/agent-automation.git`, une URL d'exemple.
- Tentatives :
  1. après l'étape 1 : `Failed to connect to github.com port 443` (réseau indisponible à ce moment-là) ;
  2. après l'étape 8 : `remote: Repository not found` (le réseau répond, le dépôt n'existe pas).
- Non tenté volontairement : créer un dépôt, changer l'URL du remote ou pousser ailleurs — ce choix appartient à l'humain.
- Contournement : tous les commits (`etape 1` à `etape 8`) existent localement sur la branche `agent/build`.
- Résolution : l'humain a fourni l'URL `https://github.com/ghafour-benefys/ia-generative-projet` ; `origin` a été mis à jour et `agent/build` poussée.

## B2 — Aucun vrai LLM dans cet environnement (RÉSOLU le 2026-12-21)
- Ollama n'est pas installé et aucun modèle n'a été appelé, conformément aux consignes.
- Conséquence : les prompts, `run_eval.py` avec `LLM_BACKEND=ollama`, les 10 scénarios de bout en bout réels
  (section 20) et la comparaison de deux modèles (section 21, étape 8) restent à faire par l'humain.

## B3 — Téléchargement du modèle `qwen2.5:7b` interrompu (RÉSOLU le 2026-12-21)
- Contexte : Ollama 0.40.24 est installé et répond sur `http://localhost:11434`. Seul le modèle manque.
- Tentative 1 (11 h 33 → 15 h 07) : `ollama pull qwen2.5:7b` →
  `Error: max retries exceeded: read tcp 192.168.119.59:57852->172.64.190.1:443: wsarecv: An existing connection was forcibly closed by the remote host.`
- Tentative 2 (15 h 09 → 15 h 23) : même commande →
  `Error: max retries exceeded: Get "https://…r2.cloudflarestorage.com/ollama/docker/registry/v2/blobs/sha256/2b/2bada8a7…": read tcp 192.168.119.59:60115->172.64.190.1:443: wsarecv: A connection attempt failed because the connected party did not properly respond after a period of time`
- Cause constatée dans le journal Windows (Kernel-Power, événement 506) : le PC est entré 7 fois en veille moderne
  pendant le téléchargement — capot fermé (11 h 45, 12 h 56, 15 h 27), bouton d'alimentation (11 h 45),
  inactivité (12 h 37), « Austerity Battery Drain Budget Exceeded » (13 h 11), veille demandée (16 h 34).
  À 16 h 35 la batterie est à 7 %, non branchée. Le Wi-Fi a aussi changé de réseau deux fois.
- Aggravant : à chaque échec Ollama repart de 292 Mo sur 4,7 Go (l'avancement des 16 segments n'est pas conservé).
  À ~1 Mo/s il faut environ 75 minutes **sans aucune veille**.
- Non tenté volontairement : modifier les réglages d'alimentation de Windows, télécharger le modèle depuis
  une autre source que le registre officiel d'Ollama. Troisième tentative non lancée : batterie à 7 %.
- Ce qu'il faut de l'humain : brancher le PC sur secteur, laisser le capot ouvert, rester sur un seul réseau
  Wi-Fi pendant ~1 h 15, puis relancer `ollama pull qwen2.5:7b` (ou demander à l'agent de continuer).
- Reste à faire ensuite : test JSON direct, `/health`, `scripts/smoke_test.py`, `docs/RESULTATS_PHASE1.md`.
- Résolution (2026-12-21) : PC branché sur secteur et maintenu éveillé ; la 4e exécution de `ollama pull qwen2.5:7b`
  (la 3e avait été arrêtée à la demande de l'humain) s'est terminée en 28 minutes à 3–5 Mo/s. B2 est levé du même coup :
  Ollama 0.40.24 et `qwen2.5:7b` sont installés, premiers résultats dans `docs/RESULTATS_PHASE1.md`.
