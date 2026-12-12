# Build SSH Vault: app folder (PyInstaller), portable ZIP, installer (if Inno Setup is installed), SHA256SUMS.
# Usage (from the repo root):  powershell -ExecutionPolicy Bypass -File packaging\build.ps1 [-Python path\to\python.exe] [-SkipTests]
param(
    [string]$Python = "",
    [switch]$SkipTests
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (-not $Python) {
    $Python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
}
$version = & $Python -c "import sshvault; print(sshvault.__version__)"
Write-Host "Building SSH Vault $version with $Python"

if (-not $SkipTests) {
    & $Python -m pytest tests -q
    if ($LASTEXITCODE -ne 0) { throw "Tests failed" }
}

& $Python packaging\make_assets.py
if ($LASTEXITCODE -ne 0) { throw "Asset generation failed" }
& $Python -m PyInstaller packaging\sshvault.spec --noconfirm --distpath dist --workpath build\pyi
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

# Portable build: same files plus portable.txt (data is kept in a 'data' folder next to the exe)
$portable = "dist\SSHVault-$version-portable"
if (Test-Path $portable) { Remove-Item $portable -Recurse -Force }
Copy-Item dist\SSHVault $portable -Recurse
Set-Content "$portable\portable.txt" "SSH Vault portable mode: all data is stored in the 'data' folder next to SSHVault.exe." -Encoding utf8
$zip = "dist\SSHVault-$version-portable.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path "$portable\*" -DestinationPath $zip
Remove-Item $portable -Recurse -Force

# Installer
$iscc = foreach ($base in @(${env:ProgramFiles(x86)}, $env:ProgramFiles, "$env:LOCALAPPDATA\Programs")) {
    foreach ($major in @(7, 6)) {
        $candidate = Join-Path $base "Inno Setup $major\ISCC.exe"
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { $candidate }
    }
}
$iscc = $iscc | Select-Object -First 1
if (-not $iscc) {
    # Chocolatey exposes the compiler as a shim, including when it uses a custom install directory.
    $iscc = Get-Command ISCC.exe -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty Source
}
if ($iscc) {
    & $iscc "/DAppVersion=$version" packaging\installer.iss
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
    if (-not (Test-Path -LiteralPath "dist\installer\SSHVault-Setup-$version.exe" -PathType Leaf)) {
        throw "Inno Setup did not produce SSHVault-Setup-$version.exe"
    }
} elseif ($env:GITHUB_ACTIONS -eq "true") {
    throw "Inno Setup compiler not found. The GitHub build requires the Windows installer."
} else {
    Write-Warning "Inno Setup compiler not found: installer not built (portable ZIP and app folder are ready)."
}

# Checksums
$files = @(Get-ChildItem dist\*.zip) + @(Get-ChildItem dist\installer\*.exe -ErrorAction SilentlyContinue)
$lines = foreach ($f in $files) { "{0}  {1}" -f (Get-FileHash $f.FullName -Algorithm SHA256).Hash.ToLower(), $f.Name }
Set-Content dist\SHA256SUMS.txt $lines -Encoding ascii
Write-Host "Done:"; $lines | ForEach-Object { Write-Host "  $_" }
