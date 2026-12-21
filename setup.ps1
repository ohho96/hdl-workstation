# setup.ps1 - install or repair the HDL toolchain on Windows. Safe to run again.
#
#   .\setup.ps1            install what's missing, then run a quick check
#   .\setup.ps1 -Update    also upgrade every MSYS2 package (may pull a newer GCC/Verilator;
#                          re-run .\hdl.ps1 afterwards to confirm nothing broke)
#
# On a machine where scripts are blocked, run:
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1
[CmdletBinding()]
param([switch]$Update)
$ErrorActionPreference = 'Stop'

$Msys = 'C:\msys64'
$Bash = "$Msys\usr\bin\bash.exe"
$Packages = 'iverilog verilator ghdl-llvm gtkwave yosys z3 make gcc python python-pip' -split ' ' |
    ForEach-Object { "mingw-w64-ucrt-x86_64-$_" }

function Invoke-Msys([string]$cmd) {
    $env:MSYSTEM = 'UCRT64'; $env:CHERE_INVOKING = '1'
    & $Bash -lc $cmd
    if ($LASTEXITCODE -ne 0) { throw "MSYS2 command failed ($LASTEXITCODE): $cmd" }
}

Push-Location $PSScriptRoot
try {
    # 1. MSYS2
    if (-not (Test-Path $Bash)) {
        Write-Host '==> Installing MSYS2 (winget)' -ForegroundColor Cyan
        winget install --id MSYS2.MSYS2 -e --accept-source-agreements --accept-package-agreements --silent
        if (-not (Test-Path $Bash)) { throw 'MSYS2 install failed' }
        $Update = $true  # a fresh MSYS2 must be brought up to date once
    } else {
        Write-Host "==> MSYS2 found at $Msys" -ForegroundColor Cyan
    }

    # 2. Packages
    if ($Update) {
        Write-Host '==> Upgrading MSYS2 (runs twice: the first pass may only update pacman itself)' -ForegroundColor Cyan
        Invoke-Msys 'pacman -Syu --noconfirm'
        Invoke-Msys 'pacman -Syu --noconfirm'
    }
    Write-Host '==> Installing HDL packages (skips ones already present)' -ForegroundColor Cyan
    Invoke-Msys "pacman -S --needed --noconfirm $($Packages -join ' ')"

    # 3. Python venv for cocotb
    if (-not (Test-Path '.venv\bin\python.exe')) {
        Write-Host '==> Creating .venv' -ForegroundColor Cyan
        Invoke-Msys 'python -m venv .venv'
    }
    Write-Host '==> Installing Python packages from requirements.txt' -ForegroundColor Cyan
    Invoke-Msys '.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt'

    Write-Host '==> UVM library for the UVM examples' -ForegroundColor Cyan
    try { Invoke-Msys '.venv/bin/python tools/uvm.py fetch' }
    catch { Write-Host '   Could not download it now; "hdl uvm" will try again.' -ForegroundColor Yellow }

    # 4. Check
    Write-Host '==> Tool versions' -ForegroundColor Cyan
    Invoke-Msys 'verilator_bin --version; yosys -V; iverilog -V 2>&1 | head -1; ghdl --version | head -1; .venv/bin/python -c "import cocotb; print(\"cocotb\", cocotb.__version__)"'
    Write-Host '==> Quick check: lint, synthesis and counter test in both languages' -ForegroundColor Cyan
    & "$PSScriptRoot\hdl.cmd" lint synth cocotb MODS=counter
    if ($LASTEXITCODE -ne 0) { throw 'quick check failed' }
    # 5. Optional local AI (ai-fix / ai-port). Not installed by this script: models are large.
    Write-Host '==> Local AI (optional)' -ForegroundColor Cyan
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        & "$PSScriptRoot\hdl.cmd" ai-status
        if ($LASTEXITCODE -ne 0) { Write-Host '   AI features unavailable until Ollama runs with the model (see README).' -ForegroundColor Yellow }
    } else {
        Write-Host '   Ollama not installed: ai-fix / ai-port unavailable. See README "Local AI" to set it up.' -ForegroundColor Yellow
    }
    Write-Host "`nSetup OK. Run hdl help to see what's available." -ForegroundColor Green
} finally {
    Pop-Location
}
