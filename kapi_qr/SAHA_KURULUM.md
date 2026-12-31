# SC500D Yerel Köprü — Saha Kurulum ve Dayanıklılık Kılavuzu

Bu kılavuz, güvenlik odasındaki Windows PC + SC500D geçiş terminalinin **kesintisiz (offline-first)** ve güvenli biçimde sahaya kurulması içindir.

## 1. Donanım ve Elektrik
- **UPS (Kesintisiz Güç Kaynağı):** Güvenlik PC'si, modem/router ve SC500D (12V 1A–2A adaptör) mutlaka aynı hat UPS'ine bağlanmalıdır.
- **BIOS Ayarı:** *"Restore on AC/Power Loss"* seçeneğini **`Power On`** yapın; uzun kesintiden sonra elektrik gelince PC otomatik açılsın.
- **Röle Bağlantısı:** SC500D `Lock_NO` / `Lock_COM` (ve varsa SmartKeyPass rölesi) kapı motorunun `OPEN` klemensine paralel bağlanabilir. Sunucu çift pulse göndermeyecek şekilde yönlendirir (K6).

## 2. Windows PC Hazırlığı
- Uyku ve hazırda bekletmeyi kapatın (Yönetici PowerShell):
  ```powershell
  powercfg /change standby-timeout-ac 0
  powercfg /change hibernate-timeout-ac 0
  powercfg /hibernate off
  ```
- **Windows Update Aktif Saatleri:** Otomatik yeniden başlatmayı gece 03:00–05:00 penceresine sınırlayın veya bakım planına alın.
- **Saat ve Saat Dilimi:** `UTC+3 (Istanbul)` sabit olmalı; NTP (`time.windows.com`) açık tutulmalı (TOTP QR ve `GQ1` doğrulaması ±1 dilim = ±30 sn toleransla çalışır).

## 3. Ağ ve Modem Ayarları
- **Sabit Yerel IP (DHCP Reservation):** Modem üzerinden hem Güvenlik PC'ye (ör. `192.168.1.103`) hem SC500D'ye (ör. `192.168.1.112`) sabit LAN IP tanımlayın.
- **İstemci Yalıtımı (Client / AP Isolation): KAPALI** olmalıdır; aksi halde telefonlar `LOCALCTRL v2/v3` (UDP `8765`) üzerinden köprüye ulaşamaz.
- **Aynı Alt Ağ:** Güvenlik PC'si, SC500D ve sakinlerin bağlandığı site Wi-Fi ağı aynı yerel ağda (aynı subnet) bulunmalıdır.
- **Kapıda Wi-Fi Kapsaması:** Telefonla NFC/yerel açma için kapı önünde sinyal seviyesi tercihen **≥ -70 dBm** olmalıdır.
- **SC500D Sunucu Ayarı:** `Domain = No`, Server IP = `<Güvenlik PC Sabit IP>`, Port = `7788`.

## 4. Yerel Güvenlik (`config.json`)
- **`allowed_devices` (SN + IP izin listesi):** Sahada mutlaka doldurun; listede olmayan bağlantılar `4003` ile reddedilir ve `security_rejected` olarak kaydedilir.
  ```json
  "allowed_devices": [
    { "sn": "SC500D R11033", "ip": "192.168.1.112" }
  ]
  ```
- **`local_api_key`:** Sahada güçlü, rastgele bir anahtar tanımlayın. Boş bırakılırsa güvenlik gereği yerel panel **yalnızca `127.0.0.1`** üzerinden erişilebilir (ağa açılmaz).
- **`cors_allowed_origins`:** `"*"` yerine yalnız izin verilen panel/istemci origin'lerini yazın (ör. `"http://127.0.0.1:8080,http://localhost:8080"`).
- **DPAPI:** `api_token` değeri Windows üzerinde ilk açılışta otomatik olarak DPAPI ile şifrelenir; düz metin saklanmaz.
- **Güvenlik Duvarı:** TCP `7788`, TCP `8080` ve UDP `8765` (giriş/çıkış) **yalnız `Private,Domain`** profilinde açıktır. Modemde **dışarıdan port yönlendirme (WAN) YAPMAYIN**.

## 5. Windows Servisi Kurulumu (NSSM)
1. [nssm.cc](https://nssm.cc) üzerinden `nssm.exe` dosyasını `sc500_server\` klasörüne koyun.
2. Yönetici PowerShell ile çalıştırın:
   ```powershell
   cd C:\Users\technopc\Desktop\kapi_qr\sc500_server
   .\install_service_nssm.ps1
   ```
   - Çökme durumunda **5 saniye** sonra otomatik yeniden başlatır.
   - `logs\bridge_stdout.log` ve `logs\bridge_stderr.log` dosyalarını 5 MB'ta bir döndürür.
   - NSSM yoksa yedek olarak `.\install_autostart.ps1` (Zamanlanmış Görev) veya elle başlatma için `start.bat` kullanılabilir.

## 6. Pasif NFC Etiketi Montajı (F4c)
- Metal kapı / direk yüzeylerinde **Anti-Metal (on-metal) `NTAG213` veya `NTAG215`** etiket kullanın.
- RF alan çakışmasını önlemek için SC500D'nin dahili 13.56 MHz okuyucu bobininden **en az 5–8 cm uzağa** yapıştırın.
- Etiketi uygulama içindeki **Kapı NFC Etiketi Yaz** aracıyla (Yönetici / Süper Kullanıcı) yazıp doğruladıktan sonra **kalıcı salt-okunur kilitleyin**.

## 7. 24 Saatlik Dayanıklılık ve İzleme
- İlk saha gününde 24 saat boyunca şunları kontrol edin:
  - `GET http://127.0.0.1:8080/api/health` → `ok: true`, `online_devices` dolu, `unsynced_events` normalde `0`.
  - `logs\bridge_stdout.log` → beklenmeyen `1006` kopma döngüsü yok; gizli token / kart no / TOTP sırrı görünmüyor.
  - `sc500_bridge.db-wal` dosya boyutu stabil, RAM kullanımı sabit.
  - İnternet kesinti testi (modem WAN kablosu çıkar → kart/PIN/QR/Wi-Fi açma → 30 dk sonra WAN tak → tüm loglar sunucuda tekil olarak görünmeli).
