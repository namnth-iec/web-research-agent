# start-demo.ps1 - Bat app (container) + Grafana qua Cloudflare quick tunnel, in ra 2 link public.
# URL trycloudflare.com doi moi lan tunnel khoi dong lai: chay truoc gio demo va cap nhat link trong slide.
# Tat: docker compose --profile demo down
Set-Location $PSScriptRoot
docker compose --profile demo up -d --build
if ($LASTEXITCODE -ne 0) { throw "docker compose loi" }

foreach ($svc in "tunnel-app", "tunnel-grafana") {
    $url = $null
    for ($i = 0; $i -lt 30 -and -not $url; $i++) {
        Start-Sleep -Seconds 2
        $match = docker compose logs $svc | Select-String -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' | Select-Object -Last 1
        if ($match) { $url = $match.Matches[0].Value }
    }
    Write-Host ("{0,-15} -> {1}" -f $svc, $(if ($url) { $url } else { "chua co URL, xem: docker compose logs $svc" }))
}
Write-Host "App: mo <link app>/briefings, nhap APPROVAL_TOKEN de chat, chay pipeline va duyet."
