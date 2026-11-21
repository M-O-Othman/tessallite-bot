# Tessallite bot link: the only command Jonny's key may run on roshmagicbook (owner, 21 Nov 2026, Q9).
# C:\ProgramData\ssh\administrators_authorized_keys (shared by every administrator, hence the
# account check below):
#   restrict,from="127.0.0.1,::1",command="powershell.exe -NoProfile -ExecutionPolicy Bypass -File
#   D:/tessallite-bot-link/entry.ps1" <Jonny's key>
# from= admits the key only through the tunnel (the reverse forward lands on this PC's loopback).
#
#   status                    who is signed in, Excel, the installed harness, the tunnel
#   run scenarios/<name>.yaml runs installed scenarios (* allowed) in the signed-in desktop session
#
# Nothing sent over the link is executed: Jonny chooses only which installed scenarios run. The
# harness itself is installed by the coordinator from reviewed code on main (install.ps1, run with
# the coordinator's own key), because codex is an administrator on a PC inside the owner's network
# (owner, 21 Nov 2026: "i do not want the local network to become vulnerable"). Every call is
# logged to D:\tessallite-bot-link\entry.log.
$ErrorActionPreference = 'Stop'
$link = 'D:\tessallite-bot-link'
$root = 'D:\tessallite-vm1-harness'
$task = 'TessalliteVm1Harness'
$request = "$env:SSH_ORIGINAL_COMMAND".Trim()
$words = @($request -split '\s+' | Where-Object { $_ })
if (-not $words) { $words = @('status') }

function Log([string]$what) {
    $line = "$(Get-Date -Format s) $env:USERNAME from $(("$env:SSH_CLIENT" -split ' ')[0]): $what"
    Add-Content -LiteralPath (Join-Path $link 'entry.log') -Value $line -ErrorAction SilentlyContinue
}
function Fail([string]$why) { Log "refused [$request]: $why"; [Console]::Error.WriteLine($why); exit 2 }
if ($env:USERNAME -ne 'codex') { Fail 'the bot link runs only as codex' }

switch ($words[0]) {
    'status' {
        if ($words.Count -ne 1) { Fail 'usage: status' }
        Log 'status'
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
    'run' {
        if ($words.Count -ne 2 -or $words[1] -notmatch '^scenarios/[A-Za-z0-9_*-]+(\.[A-Za-z0-9_*-]+)*\.yaml$') {
            Fail 'usage: run scenarios/<name>.yaml (letters, digits, _ - . and *)'
        }
        $runner = Join-Path $root 'excel-xmla\run-portable.ps1'
        if (-not (Test-Path $runner)) { Fail 'the harness is not installed (the coordinator installs it)' }
        Log "run $($words[1])"
        & $runner -InstallRoot $root -Pattern $words[1] -TaskName $task
        $code = $LASTEXITCODE
        Log "run $($words[1]) ended with $code"
        exit $code
    }
    default { Fail 'commands: status | run scenarios/<name>.yaml' }
}
