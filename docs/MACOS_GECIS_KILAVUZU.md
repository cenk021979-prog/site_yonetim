# macOS Geliştirme Ortamına Geçiş Kılavuzu

Bu kılavuz Windows'tan Mac'e geçerken hiçbir gizli anahtarı Git'e koymadan eksiksiz ve güvenli kurulum yapmak için hazırlanmıştır.

## Sunucu Bilgileri

| Bilgi | Değer |
| --- | --- |
| VPS IP | `178.210.161.55` |
| SSH | `salihceylan@178.210.161.55` (port `22`, anahtarla giriş) |
| Web / API | `https://api.gudeteknoloji.com.tr` |
| MQTT (TLS) | `mqtt.gudeteknoloji.com.tr:8883` |
| Backend Dizini | `/var/www/site_kapi_kontrol/server` |
| Web / İndirme Dizini | `/var/www/site_kapi_kontrol/build/web` |
| Geçici Taşıma Kasası | `/home/salihceylan/mac_migration/` (taşıma bitince silinir) |
| PM2 Süreç Adı | `kapi-api` |

## 1. Gerekli Araçların Kurulumu (Mac Terminal)

```bash
# Xcode Command Line Tools
xcode-select --install

# Homebrew (yoksa)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# Temel araçlar
brew install git node@22 cocoapods platformio
brew install --cask flutter android-studio temurin@17
```

- Android Studio'yu bir kez açıp **SDK Manager** üzerinden Android SDK, Build-Tools ve Command-line Tools kurun.
- Apple Silicon (M1–M4) kullanıyorsanız gerekirse: `sudo softwareupdate --install-rosetta --agree-to-license`.

## 2. Windows'tan Mac'e Taşınacak Dosyalar (Git'te YOKTUR)

Bu dosyalar GitHub'da tutulmaz; içeriklerini asla Git'e veya sohbetlere yapıştırmayın.

### 2.1 Ön Koşul: SSH Erişimi (Ayrı Taşınır)

SSH özel anahtarı güvenlik nedeniyle sunucuya **yüklenmemiştir** (sunucuya bağlanmak için önce yerel SSH anahtarı gerekir). Yalnız şu dosyaları USB / AirDrop ile taşıyın (veya Mac'te yeni `ed25519` anahtarı üretip açık anahtarı VPS `~/.ssh/authorized_keys` dosyasına ekleyin):

| Windows Kaynak | Mac Hedef | İzin |
| --- | --- | --- |
| `%USERPROFILE%\.ssh\id_ed25519` | `~/.ssh/id_ed25519` | `chmod 700 ~/.ssh && chmod 600 ~/.ssh/id_ed25519` |
| `%USERPROFILE%\.ssh\id_ed25519.pub` | `~/.ssh/id_ed25519.pub` | `chmod 644 ~/.ssh/id_ed25519.pub` |
| `%USERPROFILE%\.ssh\known_hosts` | `~/.ssh/known_hosts` | `chmod 644 ~/.ssh/known_hosts` |

### 2.2 VPS Geçici Kasası (`salihceylan@178.210.161.55:/home/salihceylan/mac_migration/`)

4 proje dosyası web dizini dışındaki özel kasaya (`chmod 700`, dosyalar `chmod 600`) SHA-256 doğrulamasıyla yüklenmiştir. `key.properties` içindeki `storeFile` satırı Mac için hazır olarak `~/site/_anahtarlar/siteyonetim-upload.jks` şeklinde güncellenmiştir.

| VPS Kaynak (`~/mac_migration/`) | Mac Hedef | Boyut / SHA-256 (doğrulama için) |
| --- | --- | --- |
| `siteyonetim-upload.jks` | `~/site/_anahtarlar/siteyonetim-upload.jks` | `4360 B` — `a76a9cd4184df01463810ac7d289384c30d17e4a68bbea81bb144a5ced273f58` |
| `key.properties` | `<repo>/android/key.properties` | `192 B` (`storeFile=~/site/_anahtarlar/siteyonetim-upload.jks`) |
| `google-services.json` | `<repo>/android/app/google-services.json` | `1682 B` — `6647e81afbd8df9173c3fe253ae9fea856f95a6bba6769672c734a1708593f14` |
| `company_qr_tool.env` | `<repo>/company_qr_tool/.env` | `342 B` — `3434ddbac7409db34556b8e3a15a21e870169faa6c4597cc1566b0225a4981c9` |

Mac'te repo klonlandıktan sonra tek seferde çekme, izin verme, doğrulama ve **temizlik** komutları (Antigravity'ye *"docs/MACOS_GECIS_KILAVUZU.md bölüm 2.2'deki dosyaları sunucudan al ve yerleştir"* diyebilirsiniz):

```bash
# Repo kökünde (~/site/site_yonetim) çalıştırın:
mkdir -p ~/site/_anahtarlar
SCP_OPTS=(-o BatchMode=yes -o PreferredAuthentications=publickey -o IdentitiesOnly=yes -P 22)
VPS="salihceylan@178.210.161.55"

scp "${SCP_OPTS[@]}" "$VPS:~/mac_migration/siteyonetim-upload.jks" ~/site/_anahtarlar/siteyonetim-upload.jks
scp "${SCP_OPTS[@]}" "$VPS:~/mac_migration/key.properties" android/key.properties
scp "${SCP_OPTS[@]}" "$VPS:~/mac_migration/google-services.json" android/app/google-services.json
scp "${SCP_OPTS[@]}" "$VPS:~/mac_migration/company_qr_tool.env" company_qr_tool/.env

chmod 600 ~/site/_anahtarlar/siteyonetim-upload.jks android/key.properties android/app/google-services.json company_qr_tool/.env
shasum -a 256 ~/site/_anahtarlar/siteyonetim-upload.jks android/app/google-services.json company_qr_tool/.env

# Tüm SHA-256 değerleri tablodakiyle eşleştiyse VPS'teki geçici klasörü silin:
ssh -o BatchMode=yes -o PreferredAuthentications=publickey -o IdentitiesOnly=yes -p 22 "$VPS" "rm -rf ~/mac_migration"
```

> **Taşınmayacaklar:** `android/local.properties` taşınmaz (`flutter pub get` Mac SDK yollarıyla yeniden üretir). `server/.env` canlı VPS'te durur; yerelde yalnız `server/.env.example` gerekir.
> **Güvenlik:** Geçiş ve SHA-256 doğrulaması tamamlandıktan sonra VPS'teki `~/mac_migration` dizinini mutlaka silin.

## 3. Depoları Klonlama ve İlk Doğrulama

```bash
mkdir -p ~/site && cd ~/site
git clone https://github.com/cenk021979-prog/site_yonetim.git
cd site_yonetim

# SSH erişim kontrolü (tek deneme)
ssh -o BatchMode=yes -o PreferredAuthentications=publickey -o IdentitiesOnly=yes -o ConnectionAttempts=1 -o ConnectTimeout=12 -p 22 salihceylan@178.210.161.55 "id -un; hostname"

# Flutter ve Backend doğrulama
flutter doctor
flutter pub get
flutter analyze
cd server && npm ci && npm run lint && npm test
```

## 4. macOS Uygulama / Android / Web Yayın Akışı

- **Mağazasız Web + Android APK yayını (Windows indirmelerini korur):**
  ```bash
  bash deploy/macos_release.sh
  ```
- **Önemli `tar` notu:** macOS BSD `tar` `--force-local` bayrağını desteklemez ve `._*` dosyaları üretebilir. Elle arşiv alırken `COPYFILE_DISABLE=1 tar -czf ...` kullanın.
- **macOS masaüstü çalıştırma:** `macos/Runner/{DebugProfile,Release}.entitlements` dosyalarına `com.apple.security.network.client` eklendiği için `flutter run -d macos` doğrudan HTTPS/MQTT erişebilir.
- **Backend canlı dağıtım:** `deploy/README.md` adımları macOS Terminal'de doğrudan çalışır (yalnız `tar` komutunda `COPYFILE_DISABLE=1` ekleyin).
- **Windows masaüstü (`.exe`) derlemesi:** Yalnız Windows'ta üretilir. Mac'ten yapılan `deploy/macos_release.sh` yayınları VPS'teki mevcut `site_yonetim_windows.zip` ve `windows_version.json` dosyalarını silmez.

## 5. ESP32 Firmware (PlatformIO)

- Mac'te seri port adı `COM15` yerine `/dev/cu.usbmodem*` veya `/dev/cu.usbserial*` şeklindedir (`ls /dev/cu.*`).
- Ayrı firmware deposu (`https://github.com/salihceylan/site_kapi_kontrol.git`) klonlanırken Windows'taki push edilmemiş yerel değişikliklerin (varsa) önce kontrol edildiğinden emin olun.

## 6. Git Index Koruması (macOS)

```bash
rm -f .git/index .git/index.lock && git reset
```
