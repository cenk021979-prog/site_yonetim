# Gude SC500D Yerel Kopru - NSSM Windows Servisi Kurulumu (Yonetici PowerShell ile calistirin)
$ErrorActionPreference = "Stop"

$ServiceName = "GudeSC500LocalBridge"
$ServerDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $ServerDir ".venv\Scripts\python.exe"
$ScriptPath = Join-Path $ServerDir "server.py"
$LogDir = Join-Path $ServerDir "logs"

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Error "Bu betik Yonetici (Administrator) PowerShell ile calistirilmalidir."
    exit 1
}

if (-not (Test-Path $PythonExe)) {
    Write-Error "Python sanal ortami bulunamadi: $PythonExe"
    exit 1
}

# 1. NSSM ikili dosyasini ara
$NssmExe = Join-Path $ServerDir "nssm.exe"
if (-not (Test-Path $NssmExe)) {
    $cmd = Get-Command nssm.exe -ErrorAction SilentlyContinue
    if ($cmd) {
        $NssmExe = $cmd.Source
    } else {
        Write-Warning "nssm.exe bulunamadi. NSSM'yi https://nssm.cc adresinden indirip $ServerDir klasorune veya PATH'e koyun."
        Write-Warning "Alternatif olarak yedek zamanlanmis gorev betigini calistirabilirsiniz: .\install_autostart.ps1"
        exit 2
    }
}

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

# 1b. config.json NTFS ACL kisitlamasi (LocalMachine DPAPI yalniz SYSTEM ve Administrators tarafindan okunabilsin)
$ConfigPath = Join-Path $ServerDir "config.json"
if (Test-Path $ConfigPath) {
    icacls $ConfigPath /inheritance:r /grant:r "SYSTEM:(F)" "Administrators:(F)" | Out-Null
}

# 2. Guvenlik duvari kurallari (yalniz Private,Domain — WAN'a kesinlikle kapali)
$FirewallRules = @(
    @{ Name = "SC500D WebSocket 7788"; Direction = "Inbound"; Protocol = "TCP"; LocalPort = 7788 },
    @{ Name = "SC500D Panel 8080"; Direction = "Inbound"; Protocol = "TCP"; LocalPort = 8080 },
    @{ Name = "SC500D LOCALCTRL UDP 8765 In"; Direction = "Inbound"; Protocol = "UDP"; LocalPort = 8765 },
    @{ Name = "SC500D LOCALCTRL UDP 8765 Out"; Direction = "Outbound"; Protocol = "UDP"; RemotePort = 8765 }
)
foreach ($rule in $FirewallRules) {
    if (-not (Get-NetFirewallRule -DisplayName $rule.Name -ErrorAction SilentlyContinue)) {
        if ($rule.LocalPort) {
            New-NetFirewallRule -DisplayName $rule.Name -Direction $rule.Direction -Protocol $rule.Protocol -LocalPort $rule.LocalPort -Profile Private,Domain -Action Allow | Out-Null
        } else {
            New-NetFirewallRule -DisplayName $rule.Name -Direction $rule.Direction -Protocol $rule.Protocol -RemotePort $rule.RemotePort -Profile Private,Domain -Action Allow | Out-Null
        }
    }
}

# 3. NSSM servisini idempotent kur / guncelle (coker ise 5 sn sonra yeniden baslat + donen log)
$existing = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if (-not $existing) {
    & $NssmExe install $ServiceName $PythonExe "`"$ScriptPath`""
} else {
    & $NssmExe set $ServiceName Application $PythonExe
    & $NssmExe set $ServiceName AppParameters "`"$ScriptPath`""
}

& $NssmExe set $ServiceName AppDirectory $ServerDir
& $NssmExe set $ServiceName DisplayName "Gude SC500D Local Bridge"
& $NssmExe set $ServiceName Description "SC500D offline-first gecis kontrol koprusu (WS 7788, LOCALCTRL UDP 8765, Panel 8080)"
& $NssmExe set $ServiceName Start SERVICE_AUTO_START
& $NssmExe set $ServiceName AppExit Default Restart
& $NssmExe set $ServiceName AppRestartDelay 5000
& $NssmExe set $ServiceName AppStdout (Join-Path $LogDir "bridge_stdout.log")
& $NssmExe set $ServiceName AppStderr (Join-Path $LogDir "bridge_stderr.log")
& $NssmExe set $ServiceName AppRotateFiles 1
& $NssmExe set $ServiceName AppRotateOnline 1
& $NssmExe set $ServiceName AppRotateBytes 5242880

& $NssmExe start $ServiceName
Write-Host "NSSM servisi hazir ve calisiyor: $ServiceName (5 sn otomatik yeniden baslatma, 5 MB donen log)."
