# Tessallite bot link: the only command Jonny's key may run on roshmagicbook (owner, 21 Nov 2026, Q9).
# C:\ProgramData\ssh\administrators_authorized_keys (shared by every administrator, hence the
# account check below):
#   restrict,from="127.0.0.1,::1",command="powershell.exe -NoProfile -ExecutionPolicy Bypass -File
#   D:/tessallite-bot-link/entry.ps1" <Jonny's key>
# from= admits the key only through the tunnel (the reverse forward lands on this PC's loopback).
#
#   status                                  who is signed in, Excel, the installed harness, the tunnel
#   install <tenant> <project> <model>      stdin: the portable harness zip (base64); installs it for
#                                           the stack on VM 1 behind the tunnel
#   run <pattern>                           runs scenarios (scenarios/<name>.yaml, * allowed) in the
#                                           signed-in desktop session and prints the result
#
# The harness itself is tessallite/tests/excel-xmla (build-portable.sh, install-portable.ps1,
# run-portable.ps1); this script only checks the request and calls it.
$ErrorActionPreference = 'Stop'
$link = 'D:\tessallite-bot-link'
$root = 'D:\tessallite-vm1-harness'
$python = 'D:\tessallite-bot-python\python.exe'
$task = 'TessalliteVm1Harness'
$slug = '^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$'
$words = @("$env:SSH_ORIGINAL_COMMAND".Trim() -split '\s+' | Where-Object { $_ })
if (-not $words) { $words = @('status') }

function Fail([string]$why) { [Console]::Error.WriteLine($why); exit 2 }
if ($env:USERNAME -ne 'codex') { Fail 'the bot link runs only as codex' }

switch ($words[0]) {
    'status' {
        "user: $env:USERNAME"
        $desktop = Get-Process explorer -IncludeUserName -ErrorAction SilentlyContinue |
            Where-Object { $_.UserName -like "*\$env:USERNAME" }
        "desktop session: $(if ($desktop) { 'signed in' } else { 'NOT signed in (Excel cannot run)' })"
        "excel running: $([bool](Get-Process EXCEL -ErrorAction SilentlyContinue))"
        $marker = Join-Path $root '.tessallite-excel-harness'
        "harness: $(if (Test-Path $marker) { (Get-Content $marker -Raw).Trim() } else { 'not installed' })"
        "tunnel: $((Get-ScheduledTask -TaskName TessalliteBotLink -ErrorAction SilentlyContinue).State)"
        exit 0
    }
    'install' {
        if ($words.Count -ne 4) { Fail 'usage: install <tenant> <project> <model>' }
        foreach ($w in $words[1..3]) { if ($w -notmatch $slug) { Fail "not a plain name: $w" } }
        $credentials = Join-Path $link 'credentials.json'
        if (-not (Test-Path $credentials)) { Fail "no ${credentials}: the test accounts for the VM 1 stack are not set up" }
        $text = [Console]::In.ReadToEnd()
        $stage = Join-Path $link ('stage-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $stage | Out-Null
        try {
            $zip = Join-Path $stage 'harness.zip'
            [IO.File]::WriteAllBytes($zip, [Convert]::FromBase64String(($text -replace '\s', '')))
            Expand-Archive -LiteralPath $zip -DestinationPath $stage
            $installer = Join-Path $stage 'excel-xmla\install-portable.ps1'
            if (-not (Test-Path $installer)) { Fail 'the package has no excel-xmla\install-portable.ps1' }
            if ((Test-Path $root) -and -not (Test-Path (Join-Path $root '.tessallite-excel-harness'))) { Fail "$root exists and is not a harness folder" }
            # VM 1 stacks share one CA (/shared/test-stack-certs); their certificates name localhost
            & $installer -InstallRoot $root -PythonExecutable $python -StackHost localhost `
                -WebPort 13000 -AddinPort 13443 -GatewayPort 18080 -JdbcPort 15433 `
                -CaBundlePath (Join-Path $link 'vm1-stack-ca.crt') `
                -Tenant $words[1] -Project $words[2] -Model $words[3] `
                -SourceHost 127.0.0.1 -SourcePort 15432 -CredentialFile $credentials -TaskName $task
            exit $LASTEXITCODE
        } finally {
            Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    'run' {
        if ($words.Count -ne 2 -or $words[1] -notmatch '^scenarios/[A-Za-z0-9_*.-]+\.yaml$') {
            Fail 'usage: run scenarios/<name>.yaml (letters, digits, _ - . and *)'
        }
        $runner = Join-Path $root 'excel-xmla\run-portable.ps1'
        if (-not (Test-Path $runner)) { Fail 'the harness is not installed: send install first' }
        & $runner -InstallRoot $root -Pattern $words[1] -TaskName $task
        exit $LASTEXITCODE
    }
    default { Fail 'commands: status | install <tenant> <project> <model> | run <pattern>' }
}
