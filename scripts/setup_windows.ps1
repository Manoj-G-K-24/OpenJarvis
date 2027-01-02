<#
.SYNOPSIS
    One-step Windows setup for this OpenJarvis fork (Personal Voice Assistant).
    Installs Python dependencies via uv (including optional speech extras),
    builds the editable openjarvis_rust extension, builds the frontend UI,
    and prepares a safe local-only default config in your home folder.
    Other operating systems (macOS / Linux) are untested.
#>
param(
    [switch]$WithVoiceExtras,
    [switch]$SkipRustBuild,
    [switch]$SkipFrontendBuild
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "=== Personal Voice Assistant Setup (Windows) ===" -ForegroundColor Cyan

# 1. Verify required tools
foreach ($tool in @("git", "uv", "node", "npm")) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        Write-Warning "Missing tool: $tool. Please install it before continuing."
    }
}

# 2. Sync Python environment (always keep extras together)
$syncArgs = @("sync", "--extra", "dev", "--extra", "server", "--extra", "framework-comparison")
if ($WithVoiceExtras) {
    $syncArgs += @("--extra", "speech", "--extra", "speech-piper", "--extra", "speech-wake", "--extra", "speech-id")
}
Write-Host "Running: uv $($syncArgs -join ' ')" -ForegroundColor Yellow
uv @syncArgs

# 3. Rebuild openjarvis_rust (uv sync uninstalls the editable Rust extension)
if (-not $SkipRustBuild) {
    $maturin = Join-Path $RepoRoot ".venv\Scripts\maturin.exe"
    $manifest = Join-Path $RepoRoot "rust\crates\openjarvis-python\Cargo.toml"
    if ((Test-Path $maturin) -and (Test-Path $manifest) -and (Get-Command "cargo" -ErrorAction SilentlyContinue)) {
        Write-Host "Building openjarvis_rust..." -ForegroundColor Yellow
        $env:PYO3_USE_ABI3_FORWARD_COMPATIBILITY = "1"
        & $maturin develop --manifest-path $manifest
    } else {
        Write-Warning "Skipping openjarvis_rust build (Rust/Cargo or maturin not found). Run manually after installing Visual Studio C++ Build Tools + Rust."
    }
}

# 4. Build frontend production bundle (offline bundled fonts & styles)
if (-not $SkipFrontendBuild) {
    if (Test-Path (Join-Path $RepoRoot "frontend\package.json")) {
        Write-Host "Building frontend..." -ForegroundColor Yellow
        Push-Location (Join-Path $RepoRoot "frontend")
        npm install
        npm run build
        Pop-Location
    }
}

# 5. Create safe local-first config ONLY if none exists (never overwrites user config)
$cfgDir = if ($env:OPENJARVIS_HOME) { $env:OPENJARVIS_HOME } else { Join-Path $HOME ".openjarvis" }
$cfgFile = Join-Path $cfgDir "config.toml"
if (-not (Test-Path $cfgFile)) {
    New-Item -ItemType Directory -Force -Path $cfgDir | Out-Null
    $defaultToml = @"
# Safe local-first default configuration (created by scripts/setup_windows.ps1)

[engine]
default = "ollama"

[intelligence]
default_model = "qwen2.5:1.5b"

[assistant]
name = "Assistant"

[analytics]
enabled = false
choice_recorded = true

[speech]
backend = "faster-whisper"
model = "tiny.en"
language = "en"
device = "cpu"
compute_type = "int8"
tts_backend = "piper"
voice_id = "en_US-lessac-medium"
allow_cloud_fallback = false
silence_seconds = 1.8
beam_size = 1
vad_filter = true
wake_word_enabled = false
wake_word = "hey_jarvis"
wake_word_threshold = 0.5
conversation_timeout_seconds = 90.0
voice_id_enabled = false
"@
    [System.IO.File]::WriteAllText($cfgFile, $defaultToml, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "Created safe default config: $cfgFile" -ForegroundColor Green
} else {
    Write-Host "Keeping existing config: $cfgFile" -ForegroundColor Green
}

Write-Host ""
Write-Host "Setup complete! Start with: scripts\start_krishna.bat" -ForegroundColor Green
Write-Host "Optional: pull a local model with: ollama pull qwen2.5:1.5b" -ForegroundColor Cyan
