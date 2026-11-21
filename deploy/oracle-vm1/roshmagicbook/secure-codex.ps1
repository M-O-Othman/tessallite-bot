# Contain the bot link's account on roshmagicbook (owner, 21 Nov 2026: "i do not want the local
# network to become vulnerable"; "it is critical to be able to change the harness"; codex becomes a
# standard account). Bot-written harness code runs as codex, so codex must not be able to harm the
# network, this PC or its owners' files. The owner runs this once, elevated (an administrator's SSH
# session). Safe to run again. Afterwards codex signs out and back in (group change).
#
#  1 SSH over the tunnel (loopback connections): keys only, codex only, no forwarding or terminal
#  2 Firewall: codex's traffic to the local network is blocked, both ways; the internet and the
#    tunnel (loopback) stay open. Other accounts and devices are not affected.
#  3 Files: codex is denied every folder that grants all signed-in users access (all of D:, and
#    those on C:), except the link's own folders
#  4 Jonny's key moves to codex's own key file (administrators' file no longer applies to codex)
#  5 codex leaves Administrators
$ErrorActionPreference = 'Stop'
$codex = 'codex'
$sid = (New-Object Security.Principal.NTAccount $codex).Translate([Security.Principal.SecurityIdentifier]).Value
$link = 'D:\tessallite-bot-link'
$open = @($link, 'D:\tessallite-bot-python', 'D:\tessallite-vm1-harness')   # the only folders codex keeps
$stamp = '20261121-codex'
function Say([string]$what) { "  $what" }

"1 SSH over the tunnel"
$config = 'C:\ProgramData\ssh\sshd_config'
$marker = '# Tessallite bot link: tunnel connections'
$text = [IO.File]::ReadAllText($config)
if ($text -notmatch [regex]::Escape($marker)) {
    Copy-Item $config "$config.bak-$stamp"
    $block = "$marker (keys only, codex only, no forwarding)`r`nMatch Address 127.0.0.1,::1`r`n" +
        (('PasswordAuthentication no', 'KbdInteractiveAuthentication no', 'AuthenticationMethods publickey',
          "AllowUsers $codex", 'AllowTcpForwarding no', 'AllowAgentForwarding no', 'AllowStreamLocalForwarding no',
          'X11Forwarding no', 'PermitTunnel no', 'PermitTTY no') | ForEach-Object { "       $_`r`n" }) -join ''
    $at = $text.IndexOf("`nMatch ")   # the first Match block wins for a keyword: go before the others
    $text = if ($at -lt 0) { $text.TrimEnd() + "`r`n`r`n" + $block } else { $text.Insert($at + 1, $block + "`r`n") }
    [IO.File]::WriteAllText($config, $text, (New-Object Text.UTF8Encoding $false))
}
& "$env:WINDIR\System32\OpenSSH\sshd.exe" -t
if ($LASTEXITCODE -ne 0) { Copy-Item "$config.bak-$stamp" $config -Force; throw 'sshd rejected the change; the previous settings are back' }
Say 'loopback logins: keys only, codex only, no forwarding'

"2 Firewall"
$lan = '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16', '100.64.0.0/10', '224.0.0.0/4',
       'fc00::/7', 'fe80::/10', 'ff00::/8'
$who = "D:(A;;CC;;;$sid)"
foreach ($direction in 'Outbound', 'Inbound') {
    $name = "Tessallite bot link: codex local network $direction"
    Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName $name -Direction $direction -Action Block -Profile Any `
        -RemoteAddress $lan -LocalUser $who -Description 'Bot-written test code runs as codex (deploy/oracle-vm1/README.md)' | Out-Null
}
Say "codex blocked from $($lan -join ', ')"

"3 Files"
foreach ($folder in $open) {
    if (-not (Test-Path $folder)) { New-Item -ItemType Directory -Path $folder | Out-Null }
}
# the link's folders: no inherited rights; administrators and SYSTEM full; codex as below
icacls $link /inheritance:r /grant:r 'SYSTEM:(OI)(CI)F' 'Administrators:(OI)(CI)F' "*${sid}:(OI)(CI)RX" | Out-Null
foreach ($log in 'entry.log', 'tunnel.log') {
    $path = Join-Path $link $log; if (-not (Test-Path $path)) { New-Item -ItemType File -Path $path | Out-Null }
    icacls $path /grant "*${sid}:M" | Out-Null
}
icacls 'D:\tessallite-bot-python' /inheritance:r /grant:r 'SYSTEM:(OI)(CI)F' 'Administrators:(OI)(CI)F' "*${sid}:(OI)(CI)RX" | Out-Null
# the harness folder is codex's own: the installer sets rights inside it
icacls 'D:\tessallite-vm1-harness' /inheritance:r /grant:r 'SYSTEM:(OI)(CI)F' 'Administrators:(OI)(CI)F' "*${sid}:(OI)(CI)F" | Out-Null
# files copied in keep rights of their own (an upload left "Authenticated Users: Modify" on
# entry.ps1): reset every file below to the folder's rights, then grant the logs again
icacls "$link\*" /reset /T /C /Q | Out-Null
icacls 'D:\tessallite-bot-python\*' /reset /T /C /Q | Out-Null
foreach ($log in 'entry.log', 'tunnel.log') { icacls (Join-Path $link $log) /grant "*${sid}:M" | Out-Null }
# an owner may grant itself rights again: the link's scripts, key and Python belong to Administrators
icacls $link /setowner Administrators /T /C /Q | Out-Null
icacls 'D:\tessallite-bot-python' /setowner Administrators /T /C /Q | Out-Null
# everything else open to all signed-in users: an explicit deny for codex (explicit rights on the
# folders above come first, so they stay usable)
$broad = 'Authenticated Users|\\Users$|Everyone'
$denied = @('D:\')
$system = 'Windows', 'Program Files', 'Program Files (x86)', 'ProgramData', 'Users', 'PerfLogs', 'Recovery',
          'TessalliteAddinCatalog'   # the add-in catalogue Excel reads
Get-ChildItem C:\ -Directory -Force -ErrorAction SilentlyContinue |
    Where-Object { $system -notcontains $_.Name -and -not $_.Name.StartsWith('$') -and $_.Name -ne 'System Volume Information' } |
    Where-Object { (Get-Acl $_.FullName -ErrorAction SilentlyContinue).Access | Where-Object {
        $_.AccessControlType -eq 'Allow' -and $_.IdentityReference -match $broad -and $_.FileSystemRights -match 'Modify|Write|FullControl' } } |
    ForEach-Object { $denied += $_.FullName }
foreach ($folder in $denied) { icacls $folder /deny "*${sid}:(OI)(CI)F" /C /Q | Out-Null }
Say "codex denied: $($denied -join ', ')"
Say "codex keeps: $($open -join ', ')"

"4 Jonny's key"
$admins = 'C:\ProgramData\ssh\administrators_authorized_keys'
$own = "C:\Users\$codex\.ssh"
$line = Get-Content $admins | Where-Object { $_ -match 'jonny-to-roshmagicbook' }
if (-not $line -and (Test-Path "$own\authorized_keys")) { $line = Get-Content "$own\authorized_keys" | Where-Object { $_ -match 'jonny-to-roshmagicbook' } }
if (-not $line -or $line -notmatch '^restrict,from="127\.0\.0\.1,::1",command=') { throw "Jonny's restricted key line was not found" }
New-Item -ItemType Directory -Force -Path $own | Out-Null
Set-Content -Encoding ascii -Path "$own\authorized_keys" -Value $line
# codex may read its key file, not change it (the key's restrictions stay as written)
icacls "$own\authorized_keys" /inheritance:r /grant:r 'SYSTEM:F' 'Administrators:F' "*${sid}:R" | Out-Null
icacls "$own\authorized_keys" /setowner Administrators | Out-Null
Copy-Item $admins "$admins.bak-$stamp"
$kept = Get-Content $admins | Where-Object { $_ -notmatch 'jonny-to-roshmagicbook' }
[IO.File]::WriteAllLines($admins, [string[]]$kept, (New-Object Text.UTF8Encoding $false))
Say "Jonny's key in $own\authorized_keys (read-only for codex)"

"5 Administrators"
if (Get-LocalGroupMember Administrators | Where-Object { $_.SID.Value -eq $sid }) { Remove-LocalGroupMember Administrators -Member $codex }
Say 'codex is a standard account from its next sign-in'

"6 Chrome Remote Desktop (must keep working; owner, 21 Nov 2026)"
# it runs as SYSTEM and LOCAL SERVICE, never as codex, so none of the above applies to it
$service = Get-Service chromoting -ErrorAction SilentlyContinue
$asCodex = Get-CimInstance Win32_Process -Filter "Name like 'remoting%'" |
    Where-Object { (Invoke-CimMethod -InputObject $_ -MethodName GetOwner).User -eq $codex }
Say "service: $(if ($service) { $service.Status } else { 'not installed' }); processes as codex: $(@($asCodex).Count)"
if (@($asCodex).Count) { Write-Warning 'a Chrome Remote Desktop process runs as codex: its direct local connections are blocked; it falls back to its internet relay' }

Restart-Service sshd
"done: sign codex out of Windows and back in"
