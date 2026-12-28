# Prépare un terminal PowerShell pour la démonstration hors Docker.
#
# Usage, dans chaque terminal (API puis interface), depuis le dossier du projet :
#     . .\scripts\demo_env.ps1
#
# Hors Docker, l'API ne lit pas le fichier .env : ce script en reprend les réglages utiles,
# choisit le modèle de démonstration (DEMO_MODEL) et garde la base SQLite locale.
# Il n'affiche aucun jeton.

$names = "LLM_BACKEND", "OLLAMA_URL", "LLM_MODEL", "DEMO_MODEL", "LLM_KEEP_ALIVE",
         "INTERNAL_EMAIL_DOMAIN", "USER_TOKENS", "ROLE_SEPARATION", "VALIDATOR_TOKEN",
         "EMAIL_CONNECTOR", "TASKS_CONNECTOR", "CRM_CONNECTOR", "CONNECTOR_TIMEOUT_S",
         "SMTP_HOST", "SMTP_PORT", "SMTP_SECURITY", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM",
         "TRELLO_KEY", "TRELLO_TOKEN", "TRELLO_BOARD_ID", "TRELLO_LIST_A_FAIRE",
         "TRELLO_LIST_EN_COURS", "TRELLO_LIST_TERMINE", "HUBSPOT_TOKEN", "HUBSPOT_STATUS_PROPERTY"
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
$env:API_URL = "http://127.0.0.1:8000"
$env:PYTHONIOENCODING = "utf-8"

Write-Host "Modele : $($env:LLM_MODEL) ($($env:LLM_BACKEND)) - base : $($env:DATABASE_URL)"
if (-not $env:USER_TOKENS) { Write-Host "ATTENTION : USER_TOKENS absent de .env, aucun profil : personne ne pourra valider." }
