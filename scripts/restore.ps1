# FINITY AI — restore a backup made by backup.ps1. ERASES the current data.
#   powershell -ExecutionPolicy Bypass -File scripts\restore.ps1 -Backup backups\20261118-2300
# Test it at least once on a copy: a backup that was never restored is not a backup.
param([Parameter(Mandatory = $true)][string]$Backup)
$ErrorActionPreference = "Stop"
$Project = (Split-Path -Leaf (Get-Location)).ToLower()
$Dir = Resolve-Path $Backup
if (-not (Test-Path "$Dir\finity.dump") -or -not (Test-Path "$Dir\minio.tgz")) { throw "Sauvegarde incomplete : $Dir" }
$answer = Read-Host "Toutes les donnees actuelles seront remplacees par $Dir. Tapez OUI pour continuer"
if ($answer -ne "OUI") { Write-Host "Annule."; exit 1 }

Write-Host "1/4 Arret de l'application..."
docker compose stop api worker web

Write-Host "2/4 Base de donnees..."
docker compose cp "$Dir\finity.dump" db:/tmp/finity.dump
docker compose exec -T db pg_restore -U postgres -d finity --clean --if-exists --no-owner --role=finity /tmp/finity.dump
docker compose exec -T db rm -f /tmp/finity.dump

Write-Host "3/4 Documents (MinIO)..."
docker compose stop minio
docker run --rm -v "${Project}_miniodata:/data" -v "${Dir}:/backup:ro" alpine sh -c "rm -rf /data/* /data/.[!.]* 2>/dev/null; tar xzf /backup/minio.tgz -C /data"
docker compose start minio

Write-Host "4/4 Redemarrage..."
docker compose up -d
Write-Host "Restauration terminee."
