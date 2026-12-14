# Run a Makefile target in the MSYS2 UCRT64 environment from PowerShell.
#   .\hdl.ps1            -> make all
#   .\hdl.ps1 sim-vhdl   -> make sim-vhdl
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Targets = @('all'))
$env:MSYSTEM = 'UCRT64'
$env:CHERE_INVOKING = '1'
Push-Location $PSScriptRoot
try {
    # Quote each argument so MODS="alu lfsr" reaches make as one value.
    $quoted = $Targets | ForEach-Object { "'" + ($_ -replace "'", "'\''") + "'" }
    & C:\msys64\usr\bin\bash.exe -lc "mingw32-make $($quoted -join ' ')"
    exit $LASTEXITCODE
} finally { Pop-Location }
