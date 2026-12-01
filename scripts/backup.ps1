# FINITY AI — full backup (database + stored documents). Run from the project folder:
#   powershell -ExecutionPolicy Bypass -File scripts\backup.ps1
# Keeps the 14 most recent backups in .\backups. Copy that folder to another disk or cloud regularly.
# IMPORTANT: the .env file (SECRET_KEY, FILE_ENCRYPTION_KEY) is NOT in the backup on purpose.
# Keep a copy of it in a password manager: without FILE_ENCRYPTION_KEY the documents cannot be read.
$ErrorActionPreference = "Stop"
$Keep = 14
$Project = (Split-Path -Leaf (Get-Location)).ToLower()
$Stamp = Get-Date -Format "yyyyMMdd-HHmm"
$Dir = Join-Path (Get-Location) "backups\$Stamp"
New-Item -ItemType Directory -Force -Path $Dir | Out-Null

Write-Host "1/3 Base de donnees..."
docker compose exec -T db pg_dump -U postgres -d finity -Fc -f /tmp/finity.dump
if ($LASTEXITCODE -ne 0) { throw "pg_dump a echoue" }
docker compose cp db:/tmp/finity.dump "$Dir\finity.dump"
docker compose exec -T db rm -f /tmp/finity.dump

Write-Host "2/3 Documents (MinIO)..."
docker run --rm -v "${Project}_miniodata:/data:ro" -v "${Dir}:/backup" alpine tar czf /backup/minio.tgz -C /data .
if ($LASTEXITCODE -ne 0) { throw "copie MinIO echouee" }

Write-Host "3/3 Nettoyage (garde les $Keep plus recentes)..."
Get-ChildItem (Join-Path (Get-Location) "backups") -Directory | Sort-Object Name -Descending |
  Select-Object -Skip $Keep | Remove-Item -Recurse -Force

$size = "{0:N1}" -f ((Get-ChildItem $Dir -Recurse | Measure-Object Length -Sum).Sum / 1MB)
Write-Host "Sauvegarde terminee : $Dir ($size Mo)"
