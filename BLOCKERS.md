# BLOCKERS — blocages rencontrés

## B1 — `git push` impossible (ouvert)
- Constat : le dépôt distant `origin` est `https://github.com/votre-pseudo/agent-automation.git` (URL d'exemple) et
  github.com:443 est injoignable depuis cet environnement (`Failed to connect to github.com port 443`).
- Tentatives : push après l'étape 1 (échec réseau) ; nouvel essai à chaque étape (voir PROGRESS.md).
- Contournement : tous les commits sont faits localement sur `agent/build`.
- À faire par l'humain : remplacer l'URL (`git remote set-url origin <vrai dépôt>`) puis `git push -u origin agent/build`.
