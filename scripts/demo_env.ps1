# Prépare un terminal PowerShell pour la démonstration hors Docker.
#
# Usage, dans chaque terminal (API puis interface), depuis le dossier du projet :
#     . .\scripts\demo_env.ps1
#
# Hors Docker, l'API ne lit pas le fichier .env : ce script en reprend les réglages utiles,
# choisit le modèle de démonstration (DEMO_MODEL) et garde la base SQLite locale.
# Il n'affiche aucun jeton.

$names = "LLM_BACKEND", "OLLAMA_URL", "LLM_MODEL", "DEMO_MODEL", "LLM_KEEP_ALIVE",
         "INTERNAL_EMAIL_DOMAIN", "USER_TOKENS", "VALIDATOR_TOKEN"
$file = Join-Path (Split-Path $PSScriptRoot -Parent) ".env"
if (-not (Test-Path $file)) {
    Write-Host "Fichier .env introuvable : copier .env.example en .env puis le remplir."
    return
}
foreach ($line in Get-Content $file -Encoding UTF8) {
    $name, $value = $line -split "=", 2
    if ($names -contains $name.Trim()) { Set-Item "Env:$($name.Trim())" $value.Trim() }
}
if ($env:DEMO_MODEL) { $env:LLM_MODEL = $env:DEMO_MODEL }
$env:DATABASE_URL = "sqlite:///./data/agent.db"
$env:API_URL = "http://localhost:8000"
$env:PYTHONIOENCODING = "utf-8"

Write-Host "Modele : $($env:LLM_MODEL) ($($env:LLM_BACKEND)) - base : $($env:DATABASE_URL)"
if (-not $env:USER_TOKENS) { Write-Host "ATTENTION : USER_TOKENS absent de .env, personne ne pourra valider." }
if (-not $env:VALIDATOR_TOKEN) { Write-Host "ATTENTION : VALIDATOR_TOKEN absent, le jeton sera a saisir dans la page Validations." }
