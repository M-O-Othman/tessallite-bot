# Bot link hardening of this PC's SSH server (owner, 21 Nov 2026). The owner runs it, elevated.
# Connections that arrive over the tunnel come from this PC's loopback. For those only: keys only
# (no password guessing of Administrator, codex or rasha from VM 1), only the account codex, no
# forwarding of any kind. Logins from the local network are unchanged.
$ErrorActionPreference = 'Stop'
$config = 'C:\ProgramData\ssh\sshd_config'
$marker = '# Tessallite bot link: tunnel connections'
$text = [IO.File]::ReadAllText($config)
if ($text -notmatch [regex]::Escape($marker)) {
    Copy-Item $config "$config.bak-20261121-botlink"
    $block = @"
$marker (keys only, codex only, no forwarding)
Match Address 127.0.0.1,::1
       PasswordAuthentication no
       KbdInteractiveAuthentication no
       AuthenticationMethods publickey
       AllowUsers codex
       AllowTcpForwarding no
       AllowAgentForwarding no
       AllowStreamLocalForwarding no
       X11Forwarding no
       PermitTunnel no
       PermitTTY no

"@
    # first Match block wins for a keyword: put this one before the existing Match blocks
    $at = $text.IndexOf("`nMatch ")
    if ($at -lt 0) { $text = $text.TrimEnd() + "`r`n`r`n" + $block } else { $text = $text.Insert($at + 1, $block) }
    [IO.File]::WriteAllText($config, $text, (New-Object Text.UTF8Encoding $false))
}
& "$env:WINDIR\System32\OpenSSH\sshd.exe" -t
if ($LASTEXITCODE -ne 0) { Copy-Item "$config.bak-20261121-botlink" $config -Force; throw 'sshd rejected the change; the previous configuration is back' }
Restart-Service sshd
"sshd: tunnel connections now keys only, codex only, no forwarding"
