# Installs the Excel harness for the bot link. Coordinator only: run it over the coordinator's own
# SSH key, never through the bot link (entry.ps1 offers no install; owner, 21 Nov 2026).
#
#   powershell -File D:\tessallite-bot-link\install.ps1 -Package <zip> -Tenant demo -Project project-demo -Model modely
#
# <zip> is tessallite/tests/excel-xmla/build-portable.sh output built from main, with the VM 1 stack CA
# (--ca-bundle /shared/test-stack-certs/tessallite-local-ca.crt). The harness reaches the stack only
# through the tunnel's gateway forward (https://localhost:18080; the certificate names localhost).
param(
    [Parameter(Mandatory = $true)][string]$Package,
    [Parameter(Mandatory = $true)][ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$')][string]$Tenant,
    [Parameter(Mandatory = $true)][ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$')][string]$Project,
    [Parameter(Mandatory = $true)][ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$')][string]$Model
)
$ErrorActionPreference = 'Stop'
$link = 'D:\tessallite-bot-link'
$root = 'D:\tessallite-vm1-harness'
$credentials = Join-Path $link 'credentials.json'
if (-not (Test-Path $credentials)) { throw "no ${credentials}: the test login for the VM 1 stack is not set up" }
if ((Test-Path $root) -and -not (Test-Path (Join-Path $root '.tessallite-excel-harness'))) { throw "$root exists and is not a harness folder" }
$stage = Join-Path $link ('stage-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage | Out-Null
try {
    Expand-Archive -LiteralPath $Package -DestinationPath $stage
    & (Join-Path $stage 'excel-xmla\install-portable.ps1') -InstallRoot $root `
        -PythonExecutable 'D:\tessallite-bot-python\python.exe' -StackHost localhost -GatewayPort 18080 `
        -Tenant $Tenant -Project $Project -Model $Model -CredentialFile $credentials `
        -CaBundlePath (Join-Path $link 'vm1-stack-ca.crt') -TaskName 'TessalliteVm1Harness'
    Add-Content -LiteralPath (Join-Path $link 'entry.log') -Value "$(Get-Date -Format s) $env:USERNAME install $(Split-Path -Leaf $Package) for $Tenant/$Project/$Model"
} finally {
    Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
}
