# macOS Geliştirme Ortamına Geçiş Kılavuzu

Bu kılavuz Windows'tan Mac'e geçerken hiçbir gizli anahtarı Git'e koymadan eksiksiz ve güvenli kurulum yapmak için hazırlanmıştır.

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

## 2. Windows'tan Mac'e Güvenli Taşınacak Dosyalar (Git'te YOKTUR)

Bu dosyaları **USB bellek / AirDrop / şifreli kasa** ile taşıyın; GitHub'a veya e-postaya **asla** koymayın:

| Windows Kaynak | Mac Hedef | İzin / Not |
| --- | --- | --- |
| `%USERPROFILE%\.ssh\id_ed25519` | `~/.ssh/id_ed25519` | `chmod 700 ~/.ssh && chmod 600 ~/.ssh/id_ed25519` |
| `%USERPROFILE%\.ssh\id_ed25519.pub` | `~/.ssh/id_ed25519.pub` | `chmod 644 ~/.ssh/id_ed25519.pub` |
| `%USERPROFILE%\.ssh\known_hosts` | `~/.ssh/known_hosts` | `chmod 644 ~/.ssh/known_hosts` |
| `G:\site\_anahtarlar\siteyonetim-upload.jks` | `~/site/_anahtarlar/siteyonetim-upload.jks` | `chmod 600` (Android release imzası — **kaybetmeyin**) |
| `G:\site_yonetim\android\key.properties` | `<repo>/android/key.properties` | `chmod 600`, `storeFile` satırını `storeFile=~/site/_anahtarlar/siteyonetim-upload.jks` yapın |
| `G:\site_yonetim\android\app\google-services.json` | `<repo>/android/app/google-services.json` | Firebase Cloud Messaging (Android) |
| `G:\site_yonetim\company_qr_tool\.env` | `<repo>/company_qr_tool/.env` | Kullanılıyorsa (`COMPANY_API_KEY`) |

> **Taşınmayacaklar:** `android/local.properties` taşınmaz (`flutter pub get` Mac SDK yollarıyla yeniden üretir). `server/.env` canlı VPS'te durur; yerelde yalnız `server/.env.example` gerekir.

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
