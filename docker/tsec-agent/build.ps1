# Build the hosted-mode agent image.
#
# The repo's root .dockerignore excludes backend/, so we stage a small build
# context here first and build from it.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ctx = Join-Path $PSScriptRoot "ctx"

if (Test-Path $ctx) { Remove-Item -Recurse -Force $ctx }
New-Item -ItemType Directory -Force (Join-Path $ctx "scripts") | Out-Null

robocopy (Join-Path $root "backend") (Join-Path $ctx "backend") /E /NFL /NDL /NJH /NJS /XD __pycache__ | Out-Null
robocopy (Join-Path $root "knowledge") (Join-Path $ctx "knowledge") /E /NFL /NDL /NJH /NJS | Out-Null
robocopy (Join-Path $root "skills") (Join-Path $ctx "skills") /E /NFL /NDL /NJH /NJS | Out-Null
Copy-Item (Join-Path $root "scripts\tsec_hosted.py") (Join-Path $ctx "scripts\tsec_hosted.py") -Force
Copy-Item (Join-Path $PSScriptRoot "Dockerfile") (Join-Path $ctx "Dockerfile") -Force

docker build -t ctf-hosted-agent:0.1 $ctx
if ($LASTEXITCODE -ne 0) { throw "docker build failed" }
docker images ctf-hosted-agent:0.1 --format "built {{.Repository}}:{{.Tag}} {{.Size}}"
