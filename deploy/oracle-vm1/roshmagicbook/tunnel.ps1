# Tessallite bot link (owner, 21 Nov 2026, Q9): keeps codex's tunnel to Jonny on Oracle VM 1 up.
#  -R 2290: Jonny reaches this PC's SSH (Jonny's key may only run entry.ps1)
#  -L 18080/13000/13443/15433/15432: Excel reaches the stack on VM 1's Deploy machine
# Started at codex's logon by the task TessalliteBotLink; reconnects after 30 seconds.
$dir = 'D:\tessallite-bot-link'
while ($true) {
    & ssh.exe -F "$dir\ssh_config" -N `
        -R 127.0.0.1:2290:127.0.0.1:22 `
        -L 127.0.0.1:18080:deploy:8080 -L 127.0.0.1:13000:deploy:3000 -L 127.0.0.1:13443:deploy:3443 `
        -L 127.0.0.1:15433:deploy:5433 -L 127.0.0.1:15432:deploy:5432 `
        jonny 2>> "$dir\tunnel.log"
    Add-Content "$dir\tunnel.log" "$(Get-Date -Format s) tunnel ended with exit $LASTEXITCODE; reconnecting in 30 s"
    Start-Sleep -Seconds 30
}
