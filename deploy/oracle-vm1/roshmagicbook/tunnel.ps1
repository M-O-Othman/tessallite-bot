# Tessallite bot link (owner, 21 Nov 2026, Q9): keeps codex's tunnel to Jonny on Oracle VM 1 up.
#  -R 2290: Jonny reaches this PC's SSH; over the tunnel the PC accepts only Jonny's key, which runs
#           only entry.ps1 (secure-codex.ps1: keys only, codex only, for loopback connections)
#  -L 18080: Excel reaches the gateway of the stack on VM 1's Deploy machine; nothing else
# Bound to this PC's loopback: nothing on the local network can use either forward.
# Started at codex's logon by the task TessalliteBotLink; reconnects after 30 seconds.
# To cut the link: Disable-ScheduledTask TessalliteBotLink; Stop-ScheduledTask TessalliteBotLink
$dir = 'D:\tessallite-bot-link'
while ($true) {
    & ssh.exe -F "$dir\ssh_config" -N `
        -R 127.0.0.1:2290:127.0.0.1:22 `
        -L 127.0.0.1:18080:deploy:8080 `
        jonny 2>> "$dir\tunnel.log"
    Add-Content "$dir\tunnel.log" "$(Get-Date -Format s) tunnel ended with exit $LASTEXITCODE; reconnecting in 30 s"
    Start-Sleep -Seconds 30
}
