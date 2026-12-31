# Gude Yerel Kopru - Windows Acilisinda Otomatik Baslatma (Yonetici PowerShell ile calistirin)
$TaskName = "GudeSC500LocalBridge"
$ServerDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $ServerDir ".venv\Scripts\python.exe"
$ScriptPath = Join-Path $ServerDir "server.py"

# 1. Yerel ag icin 7788 (SC500D), 8080 (Panel) ve 8765 UDP (LOCALCTRL_V2) guvenlik duvari kurallari
if (-not (Get-NetFirewallRule -DisplayName "SC500D WebSocket 7788" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName "SC500D WebSocket 7788" -Direction Inbound -Protocol TCP -LocalPort 7788 -Profile Private,Domain -Action Allow | Out-Null
}
if (-not (Get-NetFirewallRule -DisplayName "SC500D Panel 8080" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName "SC500D Panel 8080" -Direction Inbound -Protocol TCP -LocalPort 8080 -Profile Private,Domain -Action Allow | Out-Null
}
if (-not (Get-NetFirewallRule -DisplayName "SC500D LOCALCTRL UDP 8765 In" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName "SC500D LOCALCTRL UDP 8765 In" -Direction Inbound -Protocol UDP -LocalPort 8765 -Profile Private,Domain -Action Allow | Out-Null
}
if (-not (Get-NetFirewallRule -DisplayName "SC500D LOCALCTRL UDP 8765 Out" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName "SC500D LOCALCTRL UDP 8765 Out" -Direction Outbound -Protocol UDP -RemotePort 8765 -Profile Private,Domain -Action Allow | Out-Null
}

# 2. Windows acilisinda oturum acilmadan otomatik baslayan zamanlanmis gorev (SYSTEM)
$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument "`"$ScriptPath`"" -WorkingDirectory $ServerDir
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
$Principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Force | Out-Null
$ConfigPath = Join-Path $ServerDir "config.json"
if (Test-Path $ConfigPath) {
    icacls $ConfigPath /inheritance:r /grant:r "SYSTEM:(F)" "Administrators:(F)" | Out-Null
}
Write-Host "Kurulum tamamlandi: '$TaskName' Windows acilisinda otomatik baslayacak."
Write-Host "Hemen baslatmak icin: Start-ScheduledTask -TaskName '$TaskName'"
