# Tessallite bot link: the only command Jonny's key may run on roshmagicbook (owner, 21 Nov 2026, Q9).
# C:\ProgramData\ssh\administrators_authorized_keys (shared by every administrator, hence the
# account check below):
#   restrict,from="127.0.0.1,::1",command="powershell.exe -NoProfile -ExecutionPolicy Bypass -File
#   D:/tessallite-bot-link/entry.ps1" <Jonny's key>
# from= admits the key only through the tunnel (the reverse forward lands on this PC's loopback).
#
#   status                              who is signed in, Excel, the installed harness, the tunnel
#   install <tenant> <project> <model>  stdin: the portable harness zip (base64), built from the
#                                       job's branch; installed for the stack behind the tunnel
#   run scenarios/<name>.yaml           runs scenarios (* allowed) in the signed-in desktop session
#
# A Bot's harness changes are tested here (owner, 21 Nov 2026: "it is critical to be able to change
# the harness"), so the harness is Bot-written code. It runs as codex, a standard account that
# secure-codex.ps1 contains: no access to the local network or to other folders on this PC, and
# no rights to change this script, its key line or the firewall ("i do not want the local network
# to become vulnerable"). Every call is logged to D:\tessallite-bot-link\entry.log.
$ErrorActionPreference = 'Stop'
$link = 'D:\tessallite-bot-link'
# in codex's own profile: codex is denied D:\ itself, and the installer's New-Item -Force checks
# every parent folder
$root = Join-Path $env:USERPROFILE 'tessallite-vm1-harness'
$python = 'D:\tessallite-bot-python\python.exe'
$task = 'TessalliteVm1Harness'
$slug = '^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$'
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
        # codex is a standard account: process owners and the management interface (CIM) are
        # refused to it over SSH. The tunnel task runs only in codex's signed-in desktop session
        # (logon trigger, interactive), so a running tunnel means codex is signed in.
        $tunnel = cmd.exe /c 'schtasks /Query /TN TessalliteBotLink /FO CSV /NH 2>nul' | ConvertFrom-Csv -Header Name, Next, State
        $state = if ($tunnel) { $tunnel.State } else { 'task not found' }
        "tunnel: $state"
        "desktop session: $(if ($state -eq 'Running') { 'signed in' } else { 'NOT signed in (Excel cannot run)' })"
        "excel running: $([bool](Get-Process EXCEL -ErrorAction SilentlyContinue))"
        $marker = Join-Path $root '.tessallite-excel-harness'
        "harness: $(if (Test-Path $marker) { (Get-Content $marker -Raw).Trim() } else { 'not installed' })"
        exit 0
    }
    'install' {
        if ($words.Count -ne 4) { Fail 'usage: install <tenant> <project> <model>' }
        foreach ($w in $words[1..3]) { if ($w -notmatch $slug) { Fail "not a plain name: $w" } }
        $credentials = Join-Path $link 'credentials.json'
        if (-not (Test-Path $credentials)) { Fail "no ${credentials}: the test login for the VM 1 stack is not set up" }
        if ((Get-ChildItem $root -Force -ErrorAction SilentlyContinue) -and -not (Test-Path (Join-Path $root '.tessallite-excel-harness'))) {
            Fail "$root holds files and is not a harness folder"
        }
        $stage = Join-Path $env:TEMP ('tessallite-harness-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $stage | Out-Null
        try {
            $zip = Join-Path $stage 'harness.zip'
            [IO.File]::WriteAllBytes($zip, [Convert]::FromBase64String(([Console]::In.ReadToEnd() -replace '\s', '')))
            Expand-Archive -LiteralPath $zip -DestinationPath $stage
            $build = Get-Content (Join-Path $stage 'excel-xmla\BUILD.txt') -TotalCount 1 -ErrorAction SilentlyContinue
            Log "install $($words[1])/$($words[2])/$($words[3]) from $build"
            $installer = Join-Path $stage 'excel-xmla\install-portable.ps1'
            if (-not (Test-Path $installer)) { Fail 'the package has no excel-xmla\install-portable.ps1' }
            # VM 1 stacks share one CA; their certificates name localhost; the tunnel forwards 18080
            & $installer -InstallRoot $root -AdoptExistingRoot -PythonExecutable $python -StackHost localhost `
                -GatewayPort 18080 -Tenant $words[1] -Project $words[2] -Model $words[3] `
                -CredentialFile $credentials -CaBundlePath (Join-Path $link 'vm1-stack-ca.crt') -TaskName $task
            $code = $LASTEXITCODE
            Log "install ended with $code"
            exit $code
        } finally {
            Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    'run' {
        if ($words.Count -ne 2 -or $words[1] -notmatch '^scenarios/[A-Za-z0-9_*-]+(\.[A-Za-z0-9_*-]+)*\.yaml$') {
            Fail 'usage: run scenarios/<name>.yaml (letters, digits, _ - . and *)'
        }
        $runner = Join-Path $root 'excel-xmla\run-portable.ps1'
        if (-not (Test-Path $runner)) { Fail 'the harness is not installed: send install first' }
        Log "run $($words[1])"
        $started = Get-Date
        & $runner -InstallRoot $root -Pattern $words[1] -TaskName $task
        $code = $LASTEXITCODE
        Log "run $($words[1]) ended with $code"
        # the report is codex's alone on this PC: print it, so the job sees what Excel did
        $report = Get-ChildItem (Join-Path $root 'excel-xmla\reports') -Directory -Filter 'run-*' -ErrorAction SilentlyContinue |
            Where-Object { $_.LastWriteTime -ge $started.AddSeconds(-5) } | Sort-Object LastWriteTime | Select-Object -Last 1
        if ($report) {
            foreach ($file in @(Get-Item (Join-Path $report.FullName 'summary.md') -ErrorAction SilentlyContinue) +
                    @(Get-ChildItem $report.FullName -Filter '*.md' | Where-Object Name -ne 'summary.md' | Sort-Object Name)) {
                "===== $($file.Name)"
                Get-Content -LiteralPath $file.FullName
            }
        } else { 'no report was written for this run' }
        $runLog = Join-Path $root 'out\run.log'
        if ($code -ne 0 -and (Test-Path $runLog)) { '===== out\run.log (last 60 lines)'; Get-Content -LiteralPath $runLog -Tail 60 }
        exit $code
    }
    default { Fail 'commands: status | install <tenant> <project> <model> | run scenarios/<name>.yaml' }
}
