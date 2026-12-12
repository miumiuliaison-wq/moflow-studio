# Idempotent installer for DeepSeek Harness native plugin `dsh-atelier-bleu`.
# Backs up DSH desktop profile package.json before modifying, installs plugin + 5 skills,
# and backfills existing generated videos into MemoryStore V2.
$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$srcPlugin = Join-Path $repoRoot 'dsh-plugin'
$dshHome = if ($env:DSH_HOME) { $env:DSH_HOME } else { Join-Path $env:USERPROFILE '.dsh' }
$dstPlugin = Join-Path $dshHome 'plugins\dsh-atelier-bleu'
$desktopProfile = Join-Path $dshHome 'profiles\desktop'
$dstNodeMod = Join-Path $desktopProfile 'node_modules\dsh-atelier-bleu'
$dstSkills = Join-Path $dshHome 'skills'

if (!(Test-Path $srcPlugin)) { throw "Missing plugin source: $srcPlugin" }
if (!(Test-Path $desktopProfile)) { throw "DeepSeek Harness desktop profile not found: $desktopProfile" }

# 1. Sync plugin into $DSH_HOME\plugins\dsh-atelier-bleu and profile node_modules
foreach ($target in @($dstPlugin, $dstNodeMod)) {
    New-Item -ItemType Directory -Path $target -Force | Out-Null
    & robocopy $srcPlugin $target /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Robocopy failed for $target (exit=$LASTEXITCODE)" }
}
Write-Host "[OK] Synced plugin -> $dstPlugin"
Write-Host "[OK] Synced profile module -> $dstNodeMod"

# 2. Sync 5 bundled skills into $DSH_HOME\skills\atelier-bleu-*
New-Item -ItemType Directory -Path $dstSkills -Force | Out-Null
Get-ChildItem (Join-Path $srcPlugin 'skills') -Directory | ForEach-Object {
    $skillDst = Join-Path $dstSkills $_.Name
    New-Item -ItemType Directory -Path $skillDst -Force | Out-Null
    Copy-Item (Join-Path $_.FullName 'SKILL.md') -Destination (Join-Path $skillDst 'SKILL.md') -Force
    Write-Host "[OK] Synced skill -> $skillDst\SKILL.md"
}

# 3. Backup and register in profiles\desktop\package.json
$pkgPath = Join-Path $desktopProfile 'package.json'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupPath = "$pkgPath.before-atelier-bleu-$stamp.bak"
if (!(Get-ChildItem $desktopProfile -Filter 'package.json.before-atelier-bleu-*.bak' -ErrorAction SilentlyContinue)) {
    Copy-Item $pkgPath $backupPath -Force
    Write-Host "[OK] Backup created -> $backupPath"
}

& uv --directory $repoRoot run python -c "
import json
from pathlib import Path

pkg_path = Path(r'$pkgPath')
data = json.loads(pkg_path.read_text(encoding='utf-8'))
deps = data.setdefault('dependencies', {})
deps['dsh-atelier-bleu'] = 'file:../../plugins/dsh-atelier-bleu'
bundles = data.setdefault('dsh', {}).setdefault('profile', {}).setdefault('bundles', [])
if 'dsh-atelier-bleu' not in bundles:
    bundles.append('dsh-atelier-bleu')
pkg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('[OK] Updated desktop profile package.json:', bundles)
"
if ($LASTEXITCODE -ne 0) { throw 'Failed to update profile package.json' }

# 4. Backfill existing generated videos into MemoryStore V2
& uv --directory $repoRoot run python -c "
from backend.memory_store import MemoryStore
m = MemoryStore()
res = m.backfill_existing_outputs()
summary = m.summary(limit=5)
print('[OK] MemoryStore backfill:', res)
print('[OK] MemoryStore summary:', {k: summary[k] for k in ('total_records', 'by_account', 'unique_used_bvs', 'unused_dances_count', 'total_points_spent')})
"
if ($LASTEXITCODE -ne 0) { throw 'MemoryStore backfill failed' }
# 5. Restart any stale local service on port 7861 so new endpoints take effect immediately
$conn = Get-NetTCPConnection -LocalPort 7861 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($conn -and $conn.OwningProcess) {
    Write-Host "[OK] Stopping stale 7861 backend PID=$($conn.OwningProcess)..."
    Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 600
}
& uv --directory $repoRoot run python -c "
import subprocess, sys
from pathlib import Path
root = Path(r'$repoRoot')
pyw = root / '.venv' / 'Scripts' / 'pythonw.exe'
subprocess.Popen(
    [str(pyw), str(root / 'service.py'), '--port', '7861'],
    cwd=str(root),
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    close_fds=True,
    creationflags=0x08000000 | 0x00000008 | 0x00000200,
)
"
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 400
    try {
        $h = Invoke-WebRequest -Uri 'http://127.0.0.1:7861/api/v1/health' -UseBasicParsing -TimeoutSec 2
        if ($h.StatusCode -eq 200) { $ready = $true; break }
    } catch {}
}
if (!$ready) { throw '7861 backend failed to restart cleanly' }
Write-Host "[OK] Fresh 7861 backend is live and healthy."
Write-Host "=== dsh-atelier-bleu installation complete! Restart DeepSeek Harness Desktop to activate. ==="
