param(
    [int]$Lanes = 8,
    [int]$Timeout = 40,
    [double]$Slot = 0.35,
    [int]$MaxContainers = 2,
    [switch]$NoWriteup
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

# A dead proxy in the environment kills every model call; the CLI probes the
# endpoint itself, but keep the obvious traps out of the child processes.
$env:HTTP_PROXY = ""
$env:HTTPS_PROXY = ""
$env:ALL_PROXY = ""
$env:DEEPSEEK_BASE_URL = "https://api.deepseek.com"
$env:LLM_TRUST_ENV = "0"
$env:CONTAINER_MEMORY_LIMIT = "512m"
$env:WRITEUP_ENABLED = "1"

$trainArgs = @(
    "scripts\train_batch.py",
    "--platform", "ctfplus",
    "--lanes", "$Lanes",
    "--slot-gb", "$Slot",
    "--timeout", "$Timeout",
    "--max-containers", "$MaxContainers",
    "--poll", "60"
)
if (-not $NoWriteup) { $trainArgs += "--writeup" }

& .\.venv\Scripts\python.exe @trainArgs
