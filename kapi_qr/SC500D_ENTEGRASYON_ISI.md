# SC500D ENTEGRASYON İŞİ — Ajan Görev Dokümanı

> **Bu doküman, SC500D (QR / kart / PIN okuyuculu geçiş terminali) cihazını sahada çalışan Site Yönetim + SmartKeyPass sistemine entegre edecek ajan içindir.**
> Baştan sona okumadan tek satır kod yazma. Kurallar bölümündeki her madde bağlayıcıdır.
>
> Hazırlanma: 31.12.2026 · Kaynak kararlar: kullanıcı ile yapılan analiz oturumu (bkz. §3)

---

## 0. Okuma Sırası (zorunlu)

1. Bu doküman (tamamı)
2. [`/AGENTS.md`](../AGENTS.md) — proje genel kuralları (özellikle 2, 3, 4, 5, 8, 10)
3. [`/.agents/rules/coding_standards.md`](../.agents/rules/coding_standards.md)
4. [`/MaCOSKurallari.md`](../MaCOSKurallari.md) — Windows/macOS ortak çalışma ve git kuralları
5. [`kapi_qr/SC500D_ENTEGRASYON_KURALLARI.md`](SC500D_ENTEGRASYON_KURALLARI.md) — SC500D protokol notları ve cihaz tuhaflıkları
6. [`docs/PLATFORM_GECIS_GENISLEME.md`](../docs/PLATFORM_GECIS_GENISLEME.md) — mevcut `card_access` modülü sözleşmesi
7. Yerel kontrol protokolü v2 (LOCALCTRL_V2) — şartname kod içindedir:
   - [`cihaz_kontrol/include/yerel_kontrol_cekirdek.h`](../cihaz_kontrol/include/yerel_kontrol_cekirdek.h)
   - [`cihaz_kontrol/include/yerel_kapi_kontrol.h`](../cihaz_kontrol/include/yerel_kapi_kontrol.h)
   - [`cihaz_kontrol/host_test/t_imza.cpp`](../cihaz_kontrol/host_test/t_imza.cpp) (bilinen-cevap test vektörleri)
   - [`lib/services/local_door_service.dart`](../lib/services/local_door_service.dart)

> [!IMPORTANT]
> **Öncelik kuralı:** Bu doküman ile `AGENTS.md` çelişirse, **daha sıkı/güvenli olan kural** uygulanır. `AGENTS.md` madde 9 ("izin isteme") bu işte geçerlidir, **ancak §1'deki kırmızı çizgilerden birine takılırsan dur ve kullanıcıya raporla** — bu bir izin sorusu değil, güvenlik durdurmasıdır.

---

## 1. KIRMIZI ÇİZGİLER — Sahadaki sistemi bozmama kuralları

Sahada **çalışan, para kazandıran** bir sistem var: SmartKeyPass (ESP32-C3 Süper Mini ve ESP32-WROOM) cihazları, mobil uygulama (Android/iOS, mağazada eski sürümler dahil), canlı VPS (`api.gudeteknoloji.com.tr`). Aşağıdakiler **kesin yasaktır**:

### 1.1 Mevcut davranış
- [ ] Mevcut hiçbir API ucunun yolunu, parametresini, yanıt alanını, hata kodunu **değiştirme veya kaldırma**. Yalnızca **ekleme** yap (yeni alanlar opsiyonel olmalı).
- [ ] `qr_access_service.js` içindeki mevcut 30 sn'lik tek kullanımlık QR akışına (GM60 / SmartKeyPass) **dokunma**. SC500D QR'ı **ayrı bir yol**dur.
- [ ] `door_access_policy.js`, `door_service.js`, `mqtt_bridge.js`, `local_token_service.js` içindeki mevcut fonksiyonların davranışını değiştirme. Gerekirse yeni fonksiyon ekle ve mevcut olanı ondan çağır; mevcut çağrıların sonucu aynı kalmalı.
- [ ] `lib/services/local_door_service.dart` ve `MainActivity.kt` Wi-Fi bağlama mantığını **değiştirme**. Bu işin hedeflerinden biri, uygulamanın bu dosyalarda **hiç değişiklik olmadan** SC500D kapısını yerel açabilmesidir (§5 F4).
  - **Tek istisna — F4b (protokol v3):** `local_door_service.dart` dosyasına v3 için **yalnızca ekleme** yapılabilir. v2 kod yolu, v2 imza fonksiyonu (`localOpenSignature`) ve v2 paket biçimi **bayt düzeyinde aynı** kalmalı; mevcut v2 testleri değiştirilmeden yeşil kalmalı. `MainActivity.kt` yine değişmez.

### 1.2 Firmware
- [ ] `cihaz_kontrol/` altındaki **hiçbir dosyayı değiştirme**. Bu işte firmware değişikliği **kapsam dışıdır**. OTA manifestlerine dokunma.

### 1.3 Veritabanı
- [ ] Mevcut tablolarda `DROP`, `RENAME`, tip değişikliği, `NOT NULL` ekleme **yasak**. Yeni tablolar ve mevcut tablolara **NULL'a izin veren** yeni sütunlar serbest.
- [ ] Her şema değişikliği **iki yerde birebir** olmalı: `server/migrations/NNN_*.sql` (son numara şu an `138`; yeni işler `139`'dan başlar) **ve** `db.js` içindeki `ensure*Schema` deseni. Mevcut örnek: `ensureCardAccessSchema` + migration `046`.
- [ ] Canlıya şema göndermeden önce `deploy/remote_rehearse_schema.sh` ile prova yap.

### 1.4 Modül bayrağı (feature flag)
- [ ] Sunucudaki tüm yeni davranış **yeni bir platform modülü** arkasında olmalı: **`sc500_access`** (Gelişmiş Geçiş Terminali). Katalogda **varsayılan KAPALI**. Mevcut modül sistemi: `docs/PLATFORM_MODUL_SISTEMI.md`.
- [ ] Modül kapalı olan sitede **hiçbir yeni kod yolu çalışmamalı**, yeni hiçbir alan mevcut yanıtlarda görünmemeli.

### 1.5 Canlı SC500D cihazı (test ortamı)
- Test cihazı: `SN: SC500D R11033`, IP `192.168.1.112`, bridge PC `192.168.1.103` (`ws://192.168.1.103:7788/pub/chat`).
- [ ] Otomatik testlerde **asla `opendoor`** gönderme (fiziksel röle). Röle testi yalnızca kullanıcı başındayken ve kullanıcı istediğinde.
- [ ] **Asla `cleanuser`, `cleanlog`, `cleanadmin`, `initsys`** gönderme. Senkron her zaman **delta**dır.
- [ ] Cihaz menüsündeki "Tüm Kayıtları Siliniz / veritabanını temizle" gibi işlemleri kullanıcıya önerme.
- [ ] Canlı dosyalara dokunma: `kapi_qr/sc500_server/sc500_bridge.db*`, `config.json`, `photos/`.

### 1.6 Git
- [ ] Public repo: `.venv/`, `*.db*`, `config.json`, `photos/`, token, gizli anahtar, `.vscode/launch.json` **asla commit edilmez**.
- [ ] `git reset --hard`, `git checkout .`, `git clean -fd`, `push --force` **yasak** (MaCOSKurallari.md).
- [ ] Commit'ler küçük ve faz bazlı; mesaj formatı mevcut geçmişle uyumlu (`feat(sc500): ...`, `fix(bridge): ...`).

### 1.7 Gizlilik / güvenlik
- [ ] Token, TOTP anahtarı, HMAC imzası, kart UID'i (tam hali), PIN **hiçbir loga** yazılmaz (`server/src/security/log_redact.js` desenini kullan).
- [ ] PIN düz metin saklanmaz (AGENTS.md madde 17).
- [ ] TOTP anahtarları sunucuda **şifreli** (AES-256-GCM, anahtar ortam değişkeninden) saklanır.

---

## 2. Mevcut Sistem Haritası

### 2.1 Bileşenler

| Bileşen | Konum | Durum |
|---|---|---|
| Uzak sunucu (Node.js + PostgreSQL + MQTT) | `server/` → VPS `/var/www/site_kapi_kontrol/server/`, PM2 `kapi-api` | Canlı |
| Mobil uygulama (Flutter) | `lib/`, `android/`, `ios/` | Canlı (mağazada eski sürümler de kullanımda) |
| SmartKeyPass firmware (ESP32) | `cihaz_kontrol/` | Sahada canlı — **dokunma** |
| SC500D Local Bridge (Python) | `kapi_qr/sc500_server/` | Yerelde çalışıyor, uzak senkron **pasif** |
| Bridge Flutter SDK (örnek) | `kapi_qr/sc500_server/flutter_sdk/` | Referans; ana uygulamaya henüz bağlı değil |

> [!NOTE]
> `C:\Users\technopc\Desktop\kapi_qr` klasörü bridge'in **canlı çalışan kopyası**dır (veritabanı ve `config.json` orada). Kaynak kodun doğruluk kaynağı **`site_yonetim/kapi_qr/`** (git'te). Kod değişikliklerini repo kopyasında yap; canlı kopyaya yalnızca kod dosyalarını kopyala, `*.db*` ve `config.json`'a dokunma.

### 2.2 Bridge'in mevcut modülleri (`kapi_qr/sc500_server/`)

| Dosya | Görev |
|---|---|
| `server.py` | Giriş noktası (WS :7788 + HTTP :8080) |
| `sc500_ws.py` | SC500D WebSocket protokolü (`reg`, `sendlog`, `sendqrcode`, `setuserinfo`, delta senkron) |
| `storage.py` | SQLite (WAL) — kullanıcılar, QR'lar, olaylar, ayarlar |
| `qr_auth.py` | QR doğrulama (şu an **site geneli ortak anahtar** — değişecek, §3 K2) |
| `remote_bridge.py` | Uzak sunucu senkronu (log ↑, kullanıcı ↓, WSS komut tüneli) — **sunucu tarafı yok** |
| `dashboard.py` + `static/` | Yerel web paneli + REST API + SSE |
| `test_bridge.py` | Uçtan uca testler (8/8 geçiyor) |
| `install_autostart.ps1`, `start.bat` | Windows otomatik başlatma |

### 2.3 SC500D protokol tuhaflıkları (bozma!)
- WebSocket'te `ping_interval=None, ping_timeout=None` zorunlu (yoksa 30–40 sn'de `1006` kopma).
- Gelen JSON'da sondaki virgüller temizlenmeden `json.loads` yapılmaz (`sanitize_json`).
- `sendlog` cevabı yalnızca 4 alan: `ret`, `result`, `cloudtime`, `access` — ve **SQLite commit'inden sonra** gönderilir.
- Açılışta asla `cleanuser`; `reg` geldiğinde delta senkron.

### 2.4 Uzak sunucuda ilgili mevcut kod
- `server/src/services/qr_access_service.js` — GM60 QR (online, tek kullanımlık) — **dokunma**
- `server/src/services/local_token_service.js` — SmartKeyPass yerel kontrol anahtarı döndürme
- `server/src/services/door_access_policy.js` — kapı açma politikası (`assertDoorOpenAllowed`)
- `server/src/modules/card_access_*.js` — kart kayıtları (`access_cards`, UID **HEX** kanonik)
- `lib/models/door_runtime_status.dart` — uygulamanın `localControl {token, ip, port}` alanını okuduğu model

---

## 3. Alınmış Kararlar (tartışmaya açma, uygula)

| # | Karar |
|---|---|
| **K1** | Güvenlik PC'si **hep açık** kabul edilir. Tasarım hedefi **internet kesintisi**dir. PC kapalıyken QR'ın çalışmaması kabul edilmiş sınırlamadır (kart/PIN cihaz hafızasından çalışmaya devam eder). |
| **K2** | SC500D QR modeli: **kişiye özel anahtarlı TOTP**. Anahtar sunucuda üretilir; internet varken telefona ve bridge'e bir kez iner. Kapıda telefon ve bridge aynı 30 sn'lik kodu **bağımsız hesaplar**; doğrulama **bridge'de** (internetsiz). |
| **K3** | QR güvenliği: site geneli ortak anahtar **kullanılmaz**; her (kişi + zaman dilimi) **tek kullanımlık**; saat kayması için **±1 dilim** tolerans; iptal = anahtarın silinmesi (internet gelince bridge'e iner). |
| **K4** | Online/offline aynı TOTP yöntemi; SC500D'li kapılarda ayrı sunucu QR akışı yok. Misafir QR'ı: geçici anahtar + bitiş tarihi + kullanım sınırı. |
| **K5** | Uygulamadan internetsiz açma: bridge, SmartKeyPass'ın **LOCALCTRL_V2** protokolünü (UDP 8765, beacon + `ch` + `HMAC-SHA256(token, "open\|UID\|ch")`) **birebir** konuşur. SC500D kapısı uygulamaya "sanal SmartKeyPass" olarak görünür; uygulama kodu değişmez. |
| **K6** | Motor bağlantısı: SC500D rölesi ve SmartKeyPass aynı OPEN klemensine paralel bağlanabilir. Kart/QR/PIN → SC500D rölesi. Uzaktan açma → kapıda SmartKeyPass çevrimiçiyse SmartKeyPass, değilse bridge. **Aynı istek için ikisine birden komut gönderilmez** (çift pulse). |
| **K7** | Uzak sunucu **tek doğruluk kaynağıdır**. `enrollid` sunucu tarafından atanır. |
| **K8** | **LOCALCTRL v3:** İnternetsiz uygulamadan açmalarda **kimin açtığı loglanmalıdır.** İmzaya `user_code` eklenir, kişiye özel türetilmiş anahtar kullanılır. v2 ile **geriye uyumlu** (eski uygulamalar v2 ile açmaya devam eder). Bu işte bridge + sunucu + uygulama tarafı yapılır (F4b); SmartKeyPass firmware'ine v3 eklenmesi **ayrı, sonraki iş**tir. |
| **K9** | **Telefonla NFC açma:** Telefonu kart gibi okutma (HCE) **kullanılmaz**. Kapı yanına pasif **NTAG213/215** etiket (sıfır sır, salt-okunur kilitli NDEF URI) konur; telefon etiketi okur → `LOCALCTRL v2/v3` (site Wi-Fi) → HTTPS (internet) → ikisi de yoksa otomatik TOTP QR ekranı (detay: `SC500D_ENTEGRASYON_KURALLARI.md §4.5`). |

---

## 4. Hedef Mimari

```mermaid
flowchart LR
    APP["Mobil Uygulama"] -->|"HTTPS (internet varken)"| SRV["Uzak Sunucu"]
    APP -.->|"UDP 8765 LOCALCTRL_V2 (site Wi-Fi)"| BR
    APP -.->|"TOTP QR (ekrandan okutma)"| SC
    SRV -->|MQTT| SKP["SmartKeyPass"]
    BR["Bridge PC (Python + SQLite)"] -->|"HTTPS + WSS (giden bağlantı)"| SRV
    SC["SC500D"] <-->|"WS :7788 (LAN)"| BR
    SC -->|Röle| MOTOR["Kapı Motoru"]
    SKP -->|Röle| MOTOR
```

**İnternet yokken çalışması gerekenler (kabul kriteri):**

| Kanal | Nasıl |
|---|---|
| Kart / PIN | SC500D hafızasından |
| QR | Telefon TOTP üretir → SC500D okur → `sendqrcode` → bridge doğrular |
| Uygulamadan açma | Telefon site Wi-Fi'ında → UDP 8765 → bridge → SC500D `opendoor` |
| Loglar | Bridge SQLite'ta birikir → internet gelince sırayla sunucuya |

---

## 5. İş Paketleri (Fazlar)

> Her faz **bağımsız olarak canlıya alınabilir** olmalı, modül kapalıyken sahaya **sıfır etki** etmeli. Bir faz bitmeden sonrakine geçme. Her fazın sonunda: testler yeşil + commit + (sunucu değiştiyse) VPS dağıtımı ve doğrulaması (AGENTS.md madde 8).

### F0 — Hazırlık ve taban çizgisi
1. `git pull`, temiz çalışma ağacı (yerel `.vscode/launch.json` ve `.vscode/settings.json` değişikliklerine dokunma).
2. **Taban testleri çalıştır ve sonuçları kaydet** (sonradan "ben bozmadım" kanıtı):
   - `cd server; npm.cmd test; npm.cmd run lint`
   - `flutter analyze; flutter test`
   - `kapi_qr/sc500_server/.venv/Scripts/python.exe kapi_qr/sc500_server/test_bridge.py`
   - `cd cihaz_kontrol/host_test` testleri (yalnız çalıştır, değiştirme)
3. Bridge'in canlı kopyasının yedeği: `sc500_bridge.db` + `config.json` → tarihli bir yedek klasörüne kopyala.
4. VPS veritabanı yedeğinin güncel olduğunu `deploy/` betikleriyle doğrula.

> Windows'ta PowerShell 5.1 kullanılıyor: `npm` yerine **`npm.cmd`**; `&&` yerine `;`.

### F1 — Sunucu: `sc500_access` modülü ve bridge altyapısı
**Kapsam:** yalnızca sunucu (`server/`).

1. Katalog: `sc500_access` modülü, listenin **sonuna**, varsayılan KAPALI (super açar).
2. Şema (migration `139_sc500_access.sql` + `ensureSc500AccessSchema`), öneri:
   - `access_bridges` — `id, site_code, bridge_uid, name, token_hash (argon2/sha256+pepper), token_last4, last_seen_at, last_status JSONB, revoked_at, created_at`
   - `access_bridge_devices` — `id, bridge_id, device_sn, door_id (site_doors), local_uid (LOCALCTRL için sanal UID), local_control_token_enc, is_active` · tekil `(bridge_id, device_sn)`
   - `access_credentials` — `id, site_code, person_id, user_code NULL, enrollid, kind ('card'|'pin'|'totp'|'guest_totp'), card_uid NULL, totp_secret_enc NULL, valid_from, valid_to, max_uses NULL, revoked_at, version BIGINT, updated_at` · tekil `(site_code, enrollid)` aktifler için
   - `access_bridge_events` — `id, site_code, bridge_id, event_uid, device_sn, kind, event_time, enrollid, access, source, detail, received_at` · **tekil `(bridge_id, event_uid)`** (idempotent)
   - `enrollid` ataması: site içinde artan sayı, sunucu atar (bridge asla üretmez).
- **Uçlar (bridge kimliği: `Authorization: Bearer <id>.<48-hex>` veya `X-Bridge-Key`):**
   - `POST /bridge/v1/claim` — anahtarı doğrula, sürüm ve aralık bilgisini al
   - `POST /bridge/v1/heartbeat` — PC/SC500D durumu, bekleyen log sayısı, saat farkı
   - `POST /bridge/v1/events/batch` — en fazla 200 olay, idempotent, `{accepted, duplicates}` döner
   - `GET /bridge/v1/credentials/sync?since=<version>` — delta (silinen/iptal edilen dahil), mevcut **`access_cards`** tablosundan tek kaynak kart listesi + şifresi çözülmüş `local_control_token` (`Cache-Control: no-store`)
   - `GET /bridge/v1/commands/wait?timeout=25` — **HTTPS Long-Polling** komut kanalı (`open_door`, `sync_now`, `ping`); her komutta `request_id`, `issued_at`, `expires_at` (≤10 sn) — sıfır yeni npm paketi, Nginx değişikliği yok, 1.9 GiB VPS RAM dostu, <100 ms komut teslimi *(WSS tüneli yerine tercih edildi)*
   - `POST /bridge/v1/commands/:id/result` — komut sonucu bildirimi (idempotent)
- **Şifreleme:** TOTP ve yerel kontrol anahtarları AES-256-GCM ile `SC500_SECRET_KEY || JWT_SECRET` anahtarıyla şifrelenir (`device_integrations_service.js` deseni; canlı `.env`'ye dokunmadan çalışır).
- **Kart tek kaynak:** Fiziksel kart UID'leri mevcut `access_cards` tablosundan (`card_access_schema.js`) senkronize edilir; `sc500_enrollments` tablosu yalnız `enrollid` ve şifreli `totp_secret_enc` tutar.
4. Yönetici uçları (`/manager/sites/:siteCode/...`): bridge ekle/iptal, cihaz–kapı eşleştir, durum gör. Yetki sırası mevcut desenle aynı: biçim (400) → yetki (403) → site (404) → modül (403).
5. Olayların kapı geçmişine yansıması: `recordDoorAccessLog` ile, `triggerType` değerleri **yeni**: `sc500_card`, `sc500_qr`, `sc500_pin`, `sc500_app_local`, `sc500_remote`. Mevcut tip değerlerini değiştirme.
6. Testler: `server/test/` altında şema, yetki matrisi, idempotent batch, delta cursor, modül kapalıyken 403.

> [!WARNING]
> Bridge'in mevcut kodu (`remote_bridge.py`) `/api/v1/access/...` yollarını varsayıyor. **Sunucuya bu yolları uydurma**; doğru sözleşmeyi sunucuda kur (`/bridge/v1/...`), sonra F2'de bridge'i ona göre güncelle. `config.example.json` uç yolları zaten yapılandırılabilir.

**Kabul:** Modül kapalıyken tüm taban testleri aynı sonucu verir; yeni testler yeşil; VPS'e dağıtıldı, `/health` OK, PM2 loglarında hata yok.

### F2 — Bridge: uzak senkron
**Kapsam:** `kapi_qr/sc500_server/`.

1. `remote_bridge.py` içinde tekrarlanan log gönderme ve kullanıcı çekme kodunu tek fonksiyonda birleştir (`sync_once_now` ile döngüler aynı kodu kullansın).
2. Yeni sözleşme: claim → heartbeat (60 sn) → events/batch → credentials/sync (version cursor) → HTTPS Long-Polling (`commands/wait`).
3. Gönderim sırası eskiden yeniye; hata durumunda üstel geri çekilme (mevcut). **Sunucu `accepted` demeden olay "senkronlandı" işaretlenmez.**
4. Bridge token'ı `config.json`'da düz metin yerine **Windows DPAPI** ile şifreli sakla (`pywin32` veya `ctypes` ile `CryptProtectData`). Eski düz metin token varsa ilk açılışta şifreliye taşı.
5. Yerel panelde yapılan kullanıcı değişiklikleri: bu fazda **salt-okuma** yap (yerelde düzenleme kapalı, "sunucudan yönetilir" uyarısı). Outbox daha sonraki iş.
6. Saat: her `reg`'de `settime`; heartbeat'te `device_time - pc_time` farkı raporlanır. Loglarda hem cihaz saati hem PC alış saati saklanır.
7. Kart numarası dönüşümü: sunucu HEX (`normalizeCardUid`), SC500D `card_no` biçimi **gerçek kartlarla doğrulanmadan** kodlanmaz. Tek bir `card_format.py` modülü yaz (HEX↔ondalık, bayt sırası). Kullanıcıdan 2–3 gerçek kartı hem uygulamanın NFC okuyucusu hem SC500D ile okutmasını iste ve eşleşmeyi test vektörü olarak ekle.

**Kabul:** İnternet kesip (modem WAN kablosu çıkarılarak) 30+ kart/PIN olayı üret → internet gelince hepsi sunucuda, **tekrar yok, kayıp yok**. Testler yeşil.

### F3 — Kişiye özel TOTP QR (K2–K4)
1. **Sunucu:** kişi için `totp_secret` üret (20 bayt, `crypto.randomBytes`), şifreli sakla. Uç: `GET /app/sc500/credentials` → sakinin yetkili olduğu SC500D kapıları için `{door_id, enrollid, secret, step: 30, digits_format, valid_to}`. Yalnızca modül açık ve kullanıcının kapı yetkisi varsa döner.
2. **QR biçimi (sabit, belgelenmiş):** `GQ1|<site_code>|<enrollid>|<step>|<hmac16>`
   - `hmac16 = lowerhex(HMAC-SHA256(secret, "GQ1|site|enrollid|step"))[0:16]`
   - SC500D tarayıcısının okuyabildiği uzunluk **canlı cihazda test edilecek** (sadece okutma testi, röle değil).
3. **Bridge (`qr_auth.py`):**
   - Kişiye özel anahtarla doğrula; `step ∈ {şimdi-1, şimdi, şimdi+1}`.
   - **Tekrar oynatma koruması:** `(enrollid, step)` SQLite'ta kullanıldı olarak işaretlenir; aynısı ikinci kez reddedilir. Eski kayıtlar 5 dk sonra temizlenir.
   - Kullanıcı aktif mi, `valid_from/valid_to`, `revoked_at` kontrolü.
   - Mevcut ortak anahtarlı yol (`offline_qr_secret`) **varsayılan kapalı** bayrak arkasına alınır (`legacy_shared_qr_enabled=false`); silinmez.
4. **Uygulama (Flutter):**
   - Yeni servis: `lib/services/sc500_qr_service.dart` (anahtarı **güvenli depoda** sakla — projede token için kullanılan mevcut yöntemle aynı).
   - SC500D kapısı için QR ekranı: 30 sn sayaçlı, ekran parlaklığı artırılmış, ekran görüntüsü uyarısı. Mevcut GM60 QR ekranını **değiştirme**; kapı türüne göre yönlendir.
   - Anahtar her uygulama açılışında ve internet geldiğinde tazelenir; iptal edilmişse yerelden silinir.
   - Taşma yasağı ve canlı yenileme kuralları (AGENTS.md 6, 7).
5. **Ortak test vektörleri:** Aynı `secret/site/enrollid/step` için Node, Python ve Dart **aynı QR metnini** üretmeli. Vektör dosyası: `kapi_qr/test_vectors/gq1.json` — üç dilin testleri bu dosyayı okur.

**Kabul:** İnternet kesikken QR ile geçiş (kullanıcı başında, röle testi kullanıcı izniyle); aynı QR 2. kez reddedilir; 60 sn önceki QR reddedilir; iptal edilen kişinin QR'ı internet geldikten sonraki ilk senkronda reddedilir.

### F4 — Bridge'de LOCALCTRL_V2 (K5)
1. Yeni modül: `kapi_qr/sc500_server/local_ctrl_v2.py` (asyncio `DatagramProtocol`, UDP **8765**).
2. Firmware'deki davranışın **birebir** kopyası:
   - Beacon ~5 sn'de bir, alt ağ yayını + `255.255.255.255`: `{"device_uid","ip","port":8765,"rssi":-40,"hw":"sc500d","ch"}`
   - `ch`: 8 rastgele bayt → 16 küçük hex; 10 sn'de bir döner; güncel + önceki kabul; başarılı açmada yenilenir; ≥20 sn eskiyse önceki de geçersiz.
   - `discover` → `{ok:true, device_uid, ch, local_control_available}`
   - `open` → sıra: token yok → `ch` geçersiz → `{"ok":false,"error":"challenge","ch":<güncel>}` · imza yanlış → `unauthorized` · aynı `ch+sig` son 3 sn → `duplicate:true` (röle **tetiklenmez**) · başarı → SC500D `opendoor` → `{ok:true, device_uid, nonce}`
   - Yanıtlar paketin **kaynak adresine**, `nonce` aynen geri yansıtılır.
   - Yalnız özel ağ (RFC1918 / link-local) kaynakları kabul edilir.
   - İmza sabit zamanlı karşılaştırılır (`hmac.compare_digest`); token/sig/ch loglanmaz.
3. **Sanal UID kuralı:** uygulama UID'yi `^[0-9A-Z_-]{4,32}$` ile doğrular; SC500D SN'sinde **boşluk var** (`SC500D R11033`). Sanal UID sunucuda atanır (ör. `SC500D_R11033`) ve `access_bridge_devices.local_uid`'de saklanır.
4. **Bilinen-cevap testi:** `cihaz_kontrol/host_test/t_imza.cpp` içindeki vektörlerle Python imzası birebir aynı olmalı; açılışta öz-test (KAT) geçmezse yerel kontrol **kapalı** kalır (firmware ile aynı fail-closed davranış).
5. **Sunucu:** SC500D kapısının çalışma zamanı durumunda uygulamanın zaten okuduğu `localControl {token, ip, port}` alanı doldurulur (`door_runtime_status.dart`). Token bridge'e `credentials/sync` ile iner (MQTT değil).
6. **Token döndürme:** `local_token_service.js`'teki döndürme tetikleyicileri (üyelik kaldırma vb.) SC500D kapıları için de çalışmalı. Mevcut fonksiyonları değiştirmeden, döndürme sonrası çağrılan **ek bir kanca** ile bridge'e senkron sinyali gönder.
7. **Windows Güvenlik Duvarı:** `install_autostart.ps1`'e UDP 8765 giriş/çıkış kuralı (yalnız Özel/Etki Alanı profili).
8. Uygulamanın beacon'daki `hw` alanını yorumlayıp yorumlamadığını kontrol et; `"sc500d"` değeri reddediliyorsa **uygulamayı değil**, bridge'in gönderdiği değeri uyumlu hale getir.

**Kabul:** Uygulama **hiç değiştirilmeden**, internetsiz, site Wi-Fi'ındaki telefondan SC500D kapısı açılır (kullanıcı başında). Python KAT testleri yeşil. Firmware testleri değişmeden yeşil.

### F4b — LOCALCTRL v3: imzada kullanıcı kimliği (K8)
**Amaç:** İnternetsiz, site Wi-Fi'ından uygulamayla yapılan açmalarda log "uygulama (yerel)" yerine **"Ahmet Yılmaz — uygulama (yerel)"** göstersin. Ayrıca tek bir sakinin yetkisi, kapıdaki herkesin anahtarı döndürülmeden iptal edilebilsin.

**Kapsam:** bridge (`local_ctrl_v2.py` → v3 desteği), sunucu, uygulama (`local_door_service.dart`'a yalnız ekleme). **Firmware'e dokunulmaz.**

1. **Kişiye özel anahtar (türetilmiş):**
   - `user_key = HMAC-SHA256(key = door_token, msg = "LCv3-user|" + user_code)` → 32 bayt, lowerhex.
   - Sunucu bunu hesaplayıp **yalnızca o kullanıcıya** verir; `door_token` uygulamaya v3'te **hiç verilmez** (v2 için mevcut alan geriye uyum nedeniyle eski uygulamalara gönderilmeye devam eder).
   - Bridge `door_token`'ı bildiği için `user_key`'i kendisi türetir; kullanıcı başına anahtar saklaması gerekmez. (Aynı yöntem ileride ESP32'de de RAM harcamadan uygulanabilir.)
2. **İmza ve paket:**
   - `msg = "open3|" + UID_BÜYÜK + "|" + ch + "|" + user_code`
   - `sig = lowerhex(HMAC-SHA256(key = user_key, msg))`
   - Paket: `{"action":"open","v":3,"target_uid","device_uid","ch","u":"<user_code>","sig","nonce"}`
   - `ch`, tek kullanımlık, `duplicate` penceresi, `challenge` hata yanıtı, kaynak adres kontrolü: **v2 ile birebir aynı** kurallar.
3. **Beacon / discover:** mevcut alanlara ek olarak `"proto":[2,3]`. Uygulama bu alanı görmezse veya kendisinde `user_key` yoksa **v2** kullanır (mevcut davranış).
4. **Bridge doğrulama sırası (v3):** `v==3` → `u` biçimi geçerli mi → `u` iptal listesinde mi (`revoked_users`, sunucudan senkron) → `ch` geçerli mi → imza (sabit zamanlı) → SC500D `opendoor` → olay `{source:"sc500_app_local", user_code:u}` olarak kaydedilir.
   - Hata kodları v2 ile aynı (`challenge`, `unauthorized`, `role_mesgul`); yeni kod yalnız `user_revoked`.
   - `v` alanı yoksa paket v2'dir → mevcut v2 yolu, olay `user_code` olmadan kaydedilir.
5. **Geçiş politikası (bridge `config.json`):** `local_ctrl_accept_v2: true` (varsayılan). Tüm sakinler v3 destekli uygulamaya geçince yönetici panelinden `false` yapılabilir; o zaman yalnız v3 kabul edilir ve anonim açma kalmaz.
6. **Sunucu:**
   - Kapı çalışma zamanı durumunda `localControl` içine **opsiyonel** yeni alanlar: `proto: 3`, `user_code`, `user_key`. Mevcut `token`, `ip`, `port` alanları aynen kalır.
   - Bir kullanıcının yetkisi kaldırıldığında: kullanıcı `revoked_users` listesine eklenir ve `credentials/sync` ile bridge'e iner (kapı anahtarını döndürmek gerekmez). v2 eski uygulamaları için mevcut anahtar döndürme davranışı korunur.
   - Gelen olaylarda `user_code` varsa kapı geçmişine kişi adıyla yazılır.
7. **Uygulama (`local_door_service.dart` — yalnız ekleme):**
   - Yeni statik fonksiyon `localOpenSignatureV3({userKey, uid, challenge, userCode})`.
   - `LocalDoorAccess` modeline opsiyonel `userKey`, `userCode`, `proto` alanları.
   - `_directUdpOpen` içinde: beacon `proto` 3'ü içeriyor **ve** `userKey` varsa v3 paketi, aksi halde mevcut v2 paketi.
   - Eski sunucu / eski bridge / SmartKeyPass (v2) ile davranış **aynı** kalmalı.
8. **Protokol şartnamesi:** `kapi_qr/LOCALCTRL_V3.md` — mesaj biçimi, anahtar türetme, hata kodları, beacon alanı, geçiş politikası, ileride firmware'e uygulanma notları.
9. **Test vektörleri:** `kapi_qr/test_vectors/localctrl_v3.json` (sabit `door_token`, `uid`, `ch`, `user_code` → beklenen `user_key` ve `sig`). Node (sunucu anahtar türetme), Python (bridge) ve Dart (uygulama) testleri aynı dosyayı okur. v2 KAT vektörleri ayrıca yeşil kalmalı.

**Kabul:**
- Yeni uygulama + internet kesik + site Wi-Fi → SC500D kapısı açılır, internet gelince sunucudaki kapı geçmişinde **kişi adıyla** görünür.
- Eski uygulama (v2) aynı kapıyı açmaya devam eder (`local_ctrl_accept_v2: true` iken).
- İptal edilen kullanıcının v3 isteği, senkron sonrası `user_revoked` ile reddedilir; diğer sakinler etkilenmez.
- SmartKeyPass cihazlarıyla yerel açma (v2) değişmeden çalışır; firmware testleri değişmeden yeşil.

### F4c — Pasif NFC Etiketi ile Kapı Açma (K9)
**Amaç:** "Kapıdaki NFC noktasına telefonu dokundur → kapı açılsın" deneyimini hem Android hem iPhone (XS+) cihazlarda, ek donanım veya HCE olmadan güvenli şekilde sağlamak.

**Kapsam:** sunucu (`.well-known` App/Universal Links + opsiyonel `trigger_source`), uygulama (Deep Link yakalama, 3–5 sn debounce, `LOCALCTRL v2/v3 → HTTPS → TOTP QR` düşüşü, yönetici etiket yazma & kilitleme ekranı). Bridge loglarında `sc500_nfc_tap_local` / `sc500_nfc_tap_remote` ayrımı. **Firmware'e dokunulmaz.**

- Uygulama aşamaları (6 aşama) ve etiket veri sözleşmesi (`https://api.gudeteknoloji.com.tr/nfc/door?s=<site_code>&d=<door_id>&u=<local_uid>` + Android AAR + `makeReadOnly` kilit): **`SC500D_ENTEGRASYON_KURALLARI.md §4.5`** ile birebir uygulanır.
- Mevcut `lib/services/nfc_card_reader_service.dart` bozulmadan genişletilir; etiket yazma/kilitleme yalnızca Yönetici / Süper Kullanıcıya açıktır.
- Metal yüzeylerde Anti-Metal `NTAG213/215` etiket kullanılır ve SC500D okuyucu bobininden en az 5–8 cm uzağa monte edilir.

**Kabul:**
- Android (uygulama kapalı/arka planda/ön planda) ve iPhone XS+ (arka plan okuma) etiket dokunuşunda ilgili kapıyı tetikler.
- Mod 1 (internet var) ve Mod 2 (internet kesik + site Wi-Fi) kapıyı açar ve logda `nfc_tap_local` / `nfc_tap_remote` olarak görünür.
- Tam çevrimdışı durumda (Wi-Fi ve mobil veri kapalı) uygulama otomatik olarak TOTP QR ekranına geçer.
- Yetkisiz kullanıcı veya kopyalanmış etiketle kapı açılmaz.

### F5 — Uzaktan açma yönlendirmesi (K6)
1. Sunucuda kapı açma isteği geldiğinde: kapının SmartKeyPass cihazı çevrimiçiyse → mevcut MQTT yolu (değişmez); değilse ve kapı SC500D'ye bağlıysa ve modül açıksa → HTTPS Long-Polling komut kuyruğu üzerinden bridge'e `open_door`.
2. Bridge çevrimdışıysa açık hata kodu: `BRIDGE_OFFLINE` (yeni kod, mevcut kodlar aynı).
3. Tek istek = tek komut. İdempotensi anahtarı `request_id`.
4. SmartKeyPass olmayan, yalnız SC500D'li kapılar da desteklenir.

**Kabul:** Modül kapalı sitede uzaktan açma davranışı bit düzeyinde aynı (testle kanıtla). Modül açık test sitesinde iki yol da doğru seçiliyor.

### F6 — Saha dayanıklılığı ve yerel güvenlik
1. Bridge'i **Windows servisi** olarak kur (NSSM veya `pywin32`); çökerse 5 sn sonra yeniden başlat. `start.bat` ve mevcut otomatik başlatma geriye dönük olarak kalsın.
2. SC500D bağlantıları için **SN + IP izin listesi** (`config.json` → `allowed_devices`); listede olmayan bağlantı reddedilir ve loglanır. Liste boşsa mevcut davranış (geriye uyum) + panelde uyarı.
3. Yerel panel: `local_api_key` sahada **zorunlu** (boşsa panel yalnızca `127.0.0.1`'den erişilebilir); CORS `*` yerine yapılandırılmış kaynaklar.
4. Bridge loglarında kişisel veri maskeleme.
5. Kurulum kılavuzu: `kapi_qr/SAHA_KURULUM.md` — UPS, BIOS "AC gelince aç", Windows Update aktif saatleri, sabit IP (DHCP rezervasyonu), modemde istemci yalıtımı kapalı / sakin Wi-Fi'ı ile aynı ağ, kapıda Wi-Fi kapsaması, Güvenlik Duvarı kuralları.

### F7 — Dokümantasyon ve saha kontrol listesi
1. `SAHA_KONTROL_LISTESI.md` — her faz için `- [ ]` test adımı + beklenen sonuç (AGENTS.md madde 5).
2. `docs/PLATFORM_SC500D_ERISIM.md` — sunucu sözleşmesi (uçlar, şema, yetki matrisi, hata kodları), `PLATFORM_GECIS_GENISLEME.md` formatında.
3. `docs/DEGISIKLIK_KAYDI.md` — kayıt.
4. `kapi_qr/SC500D_ENTEGRASYON_KURALLARI.md` — yeni protokoller (GQ1, LOCALCTRL_V2 bridge uygulaması).
5. `AGENTS.md` — bu iş için "Gelecek Ajanlar İçin Kesin Yasaklar" bölümü (mevcut madde formatında).

---

## 6. Test ve Doğrulama Protokolü

| Seviye | Ne | Ne zaman |
|---|---|---|
| Birim | Node `npm.cmd test`, Python `test_bridge.py` + yeni testler, Flutter `flutter test`, firmware host testleri (değişmeden) | Her commit öncesi |
| Çapraz dil vektörleri | GQ1 (Node/Python/Dart), LOCALCTRL_V2 KAT (C++/Python/Dart), LOCALCTRL_V3 (Node/Python/Dart) | F3, F4, F4b |
| Geriye uyum | Modül kapalı site için mevcut uç yanıtlarının anlık görüntü karşılaştırması | F1, F4, F5 |
| Canlı cihaz (röle yok) | `getdevinfo`, kullanıcı delta senkronu, QR **okutma** (bridge kararını loglar) | F2, F3 |
| Canlı cihaz (röle) | **Yalnız kullanıcı başında ve açık isteğiyle** | F3, F4, F4b, F5 kabul |
| İnternet kesintisi | Modem WAN kablosu çıkarılır; kart, PIN, QR, uygulama (Wi-Fi) denenir; 30 dk sonra internet verilir; log eksiksizliği kontrol edilir | F2–F4 kabul |
| Dayanıklılık | Bridge'i 24 saat çalıştır: bellek, bağlantı kopmaları, SQLite WAL boyutu | F6 |

---

## 7. Dağıtım ve Geri Alma

### 7.1 Sunucu (VPS)
- AGENTS.md madde 8'deki yöntem: SSH `salihceylan@178.210.161.55:22`, dosyalar `/var/www/site_kapi_kontrol/server/`, `pm2 restart kapi-api --update-env`, `pm2 logs kapi-api --lines 20 --nostream`, `/health`.
- **İlk başarısız SSH girişinde dur** (Fail2ban 1 saat engeller).
- Şema: önce `deploy/remote_rehearse_schema.sh`, sonra migration.
- Modül **kapalı** dağıtılır. Açma işlemi yalnızca kullanıcının belirttiği **test sitesinde** yapılır.

### 7.2 Geri alma planı (her faz için hazır olmalı)
- Sunucu: modülü kapat → davranış eski haline döner (kod geri alınmadan). Gerekirse önceki commit'in dosyaları + `pm2 restart`.
- Şema: yeni tablolar eklendiği için geri alma gerektirmez; **DROP yapma**.
- Bridge: önceki sürüm klasörü + yedeklenmiş `sc500_bridge.db`.
- Uygulama: yeni alanlar opsiyonel olduğundan eski uygulama sürümleri etkilenmez. Yeni uygulama sürümü modül kapalı sitede eskisiyle aynı davranır.

### 7.3 Mobil uygulama
- Mağazadaki eski sürümler **çalışmaya devam etmeli**: sunucuda zorunlu yeni alan, yeni zorunlu parametre yok.
- Yeni sürüm yayını kullanıcının işidir; ajan yalnız derler ve emülatörde (`medium_phone`, API 36) doğrular.

---

## 8. Ortam Notları (Windows geliştirme makinesi)
- Flutter 3.50.4 / Dart 3.14.4 · Gradle 9.5.0 / AGP 9.3.1 / Kotlin 2.4.20 / JDK 17 (`C:\Users\technopc\dev\jdk-17`).
- Ağ MEB SSL denetimi altında olabilir: Gradle için `GRADLE_OPTS=-Djavax.net.ssl.trustStoreType=Windows-ROOT` (kullanıcı ortam değişkeninde tanımlı). Emülatör içinden `https://api.gudeteknoloji.com.tr` `HandshakeException` verebilir; bu bir kod hatası değildir.
- Emülatör uzun süreli komut olarak (arka plan/daemon) başlatılmalı; aksi halde komut bitince kapanır.
- Bridge Python: `kapi_qr/sc500_server/.venv/Scripts/python.exe`.
- PowerShell 5.1: `npm.cmd`, komut zincirinde `;`.

---

## 9. Açık Konular (kodlamadan önce kullanıcıya sor)

| Konu | Neden |
|---|---|
| Kart numarası biçimi (HEX ↔ SC500D `card_no`) | Gerçek kartla doğrulanmadan dönüşüm kodlanmaz (F2.7) |
| SmartKeyPass firmware'ine v3 | Bu işte v3 yalnız bridge + sunucu + uygulamada yapılır (F4b). ESP32'ye v3 eklemek firmware/OTA gerektirdiği için **ayrı iş**; `LOCALCTRL_V3.md` bu işin şartnamesi olarak kullanılacak |
| Yüz tanıma | Biyometrik veri (KVKK özel nitelikli). Kullanıcı karar verene kadar yüz şablonu senkronu **yapılmaz** |
| Test sitesi | Modülün açılacağı site kodu kullanıcıdan alınır |

---

## 10. Teslim ve Raporlama

Her faz sonunda kullanıcıya **kısa Türkçe rapor**:
1. Yapılanlar (dosya bağlantılarıyla)
2. Test sonuçları (taban çizgisiyle karşılaştırmalı: önce X/X → sonra Y/Y)
3. Canlıya dağıtıldı mı, doğrulama çıktıları (`/health`, PM2 log özeti)
4. Modül durumu (hangi sitede açık/kapalı)
5. Sahaya etkisi: "Modül kapalı sitelerde davranış değişikliği yok" — kanıtıyla
6. Sonraki faz ve kullanıcıdan beklenenler (gerçek kart okutma, röle testi izni vb.)

> [!CAUTION]
> Şunlardan biri olursa **dur ve hemen raporla**: taban testlerinden biri kırmızıya döndü; canlı VPS'te `/health` hata verdi; PM2 yeniden başlatma döngüsüne girdi; SmartKeyPass cihazlarından MQTT bağlantı kopması raporlandı; SC500D'de beklenmeyen kullanıcı silinmesi görüldü. **Önce modülü kapat / önceki sürüme dön, sonra raporla.**
