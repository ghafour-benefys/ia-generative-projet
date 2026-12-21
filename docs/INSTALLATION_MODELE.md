# Installation d'Ollama et du modèle — ce qui a réellement fonctionné

Machine : Windows 11 Pro, 16 Go de RAM, pas de carte NVIDIA (détail dans [MACHINE.md](MACHINE.md)).
Date : 2026-12-19. Toutes les commandes ci-dessous sont en PowerShell, sans droits administrateur.
Source des consignes : documentation officielle <https://docs.ollama.com/windows>.

## 1. Installer Ollama

### Ce qui n'a pas fonctionné

```powershell
winget install --id Ollama.Ollama --exact --source winget --silent
```

Le paquet est le bon (éditeur Ollama, version 0.40.24), mais le téléchargement est resté à 0 octet
pendant plus de 13 minutes sur cette connexion. La commande a été arrêtée.

### Ce qui a fonctionné

1. Télécharger l'installateur officiel (2,08 Go). La connexion coupait souvent : `-C -` reprend
   le téléchargement là où il s'est arrêté.

   ```powershell
   curl.exe -L -C - --retry 100 --retry-all-errors -o OllamaSetup.exe https://ollama.com/download/OllamaSetup.exe
   ```

2. Vérifier le fichier avant de le lancer.

   ```powershell
   winget show --id Ollama.Ollama --exact --source winget      # donne l'empreinte SHA-256 attendue
   (Get-FileHash OllamaSetup.exe -Algorithm SHA256).Hash
   Get-AuthenticodeSignature OllamaSetup.exe | Format-List Status, SignerCertificate
   ```

   Résultat obtenu : empreinte `6de987ad5e448e57c198ced2e08bdbae612c622689590c9211cdae5ce350e3bb`,
   identique à celle du paquet winget ; signature **valide**, signataire « Ollama Inc. ».

3. Installer (installation pour l'utilisateur courant, aucune fenêtre administrateur n'est apparue).

   ```powershell
   Start-Process .\OllamaSetup.exe -ArgumentList "/SP-","/VERYSILENT","/NORESTART","/SUPPRESSMSGBOXES" -Wait
   ```

   Un double-clic sur `OllamaSetup.exe` puis « Install » fait la même chose.
   Fichiers installés dans `%LOCALAPPDATA%\Programs\Ollama` (3,7 Go). Le dossier est ajouté au `PATH`
   de l'utilisateur : ouvrir un **nouveau** terminal pour que la commande `ollama` soit reconnue.

4. Démarrer le service (il démarre aussi tout seul à l'ouverture de session).

   ```powershell
   Start-Process "$env:LOCALAPPDATA\Programs\Ollama\ollama app.exe"
   ```

5. Vérifier.

   ```powershell
   ollama --version                                   # ollama version is 0.40.24
   (Invoke-WebRequest -UseBasicParsing http://localhost:11434).Content      # Ollama is running
   ```

## 2. Télécharger le modèle

Modèle retenu : `qwen2.5:7b` (4,7 Go, Q4_K_M) — raison dans DECISIONS.md, n° 41.
Espace libre sur C: avant le téléchargement : 47,2 Go (42,5 Go après, seuil fixé à 15 Go).

```powershell
ollama pull qwen2.5:7b
ollama list
```

Points d'attention constatés sur cette machine :
- il a fallu **quatre lancements** de `ollama pull` : deux ont échoué (`Error: max retries exceeded`) parce que le PC
  est passé en veille (capot fermé, batterie faible) et que le Wi-Fi a changé de réseau ; un a été arrêté volontairement ;
- à chaque échec, Ollama est reparti d'environ 300 Mo : il faut donc une session **sans interruption** ;
- le lancement qui a réussi : PC branché sur secteur, capot ouvert, un seul réseau, 28 minutes à 3–5 Mo/s ;
- les modèles sont stockés dans `%USERPROFILE%\.ollama\models`.

## 3. Brancher le projet sur le modèle

Dans `.env` (fichier local, jamais versionné) :

```
LLM_BACKEND=ollama
LLM_MODEL=qwen2.5:7b
OLLAMA_URL=http://localhost:11434
```

`OLLAMA_URL=http://ollama:11434` ne sert que dans docker-compose. Hors Docker, l'application lit les
variables d'environnement (pas le fichier `.env`) ; `scripts/smoke_test.py` lit lui-même `.env`.

## 4. Vérifier

```powershell
# Test direct du modèle (réponse JSON)
$corps = @{ model = "qwen2.5:7b"; stream = $false; format = "json"; options = @{ temperature = 0 }
            messages = @(@{ role = "user"; content = "Réponds uniquement par un objet JSON avec les clés ville et pays pour la capitale de la France." }) } | ConvertTo-Json -Depth 5
Invoke-RestMethod -Uri http://localhost:11434/api/chat -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($corps))

# Santé de l'API du projet
$env:LLM_BACKEND = "ollama"; $env:LLM_MODEL = "qwen2.5:7b"; $env:OLLAMA_URL = "http://localhost:11434"
.venv\Scripts\python -m uvicorn app.main:app --port 8000
# dans un autre terminal :
(Invoke-WebRequest -UseBasicParsing http://localhost:8000/health).Content

# Cinq scénarios de bout en bout avec le vrai modèle
.venv\Scripts\python scripts\smoke_test.py
```

Les résultats obtenus sont dans [RESULTATS_PHASE1.md](RESULTATS_PHASE1.md).
Les tests automatiques (`.venv\Scripts\python -m pytest`) n'utilisent jamais Ollama : ils restent sur le LLM simulé.
