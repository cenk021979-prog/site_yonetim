# SC500D Geçiş Kontrol Entegrasyon Mimarisi ve Geliştirme Kuralları

> **Hedef Kitle:** Bu doküman, `api.gudeteknoloji.com.tr` tabanlı site yönetim ve kapı kontrol ekosistemine **SC500D** cihazını entegre edecek yazılım geliştiriciler ve yapay zeka asistanları (AI coding agents) için bağlayıcı mimari kurallar ve doğrulanmış donanım/protokol teknik özelliklerini içerir.

---

## 1. Sistem Tanımları ve Topoloji

Sistem **3 katmanlı (Edge → Local Bridge → Cloud)**, **offline-first (çevrimdışı öncelikli)** bir mimariyle çalışır:

1. **Saha Donanımları (Edge):**
   * **SC500D (TENFEI ACCESS / Timmy AI Terminal):** Ethernet (LAN) üzerinden Yerel Sunucuya bağlanan QR, RFID/NFC, PIN, röle ve 1.000.000 log kapasiteli geçiş kontrol cihazı.
   * **ESP32-C3 Röle Modülleri:** Mevcut sistemde kullanılan Wi-Fi/LAN kapı açma kontrolcüleri.
   * **Plaka Tanıma (ANPR) Kameraları:** Mevcut sistemde kamera ile plaka tespit edip kapıyı tetikleyen bileşenler.
2. **Yerel Sunucu (Local Server / Güvenlik Odası PC):**
   * Güvenlik odasında kurulu **Windows** işletim sistemli bilgisayar.
   * SC500D, ESP32-C3 ve yerel saha cihazları doğrudan bu bilgisayara yerel ağ (LAN) üzerinden bağlanır.
   * İnternet kesildiğinde dahi yerel ağ içindeki tüm geçiş kararlarını verir, kullanıcı/QR önbelleğini (SQLite) tutar ve geçiş loglarını yerel veritabanında kuyruklar.
   * Windows üzerinde **arka plan servisi (Windows Service)** olarak otomatik başlamalı ve hata durumunda kendini yeniden başlatmalıdır.
3. **Uzak Sunucu (Remote Server — `api.gudeteknoloji.com.tr`):**
   * Ticari sunucu (VPS/Bulut).
   * Mevcut site yönetim uygulaması, kullanıcı/yetki yönetimi, mobil uygulama API'si, plaka tanıma kayıtları ve merkezi kapı açma iş mantığı burada çalışır.

```text
[Mobil Uygulama / Site Yönetim Web]
                │  HTTPS / WSS
                ▼
┌─────────────────────────────────────────┐
│   Uzak Sunucu: api.gudeteknoloji.com.tr │
│   (Site Yönetimi, Yetki, Log, Mobil)    │
└───────────────────▲─────────────────────┘
                    │ Outbound Kalıcı WSS / HTTPS (NAT/Port Açma Gerekmez)
                    │ (İnternet kesilince yerel kuyrukta bekler, gelince senkronlar)
┌───────────────────▼─────────────────────┐
│   Yerel Sunucu (Güvenlik Odası Windows) │
│   - SC500D WebSocket Server (:7788)     │
│   - Yerel SQLite (Kullanıcı/QR/Log DB)  │
│   - ESP32-C3 & Plaka Sistemi Köprüsü    │
└─────────▲───────────────────────▲───────┘
          │ LAN (ws://IP:7788)    │ LAN
   ┌──────┴──────┐        ┌───────┴───────┐
   │   SC500D    │        │  ESP32-C3 /   │
   │ (SH21 V4.1) │        │  ANPR Kamera  │
   │ 100K Kart   │        └───────────────┘
   │ 1M Log      │
   └─────────────┘
```

---

## 2. Doğrulanmış SC500D Donanım ve Protokol Bilgileri

Canlı cihaz üzerinde (`SC500D R11033`) doğrulanan gerçek değerler:

* **Donanım / Kart:** `SH21 V4.1` (TENFEI ACCESS / Shenzhen Union Timmy Technology tabanlı, gömülü Linux).
* **Firmware:** `ai518_f40v_v2.20` (Orijinal firmware korunur; cihaz içi özel firmware yazılmaz).
* **Kapasite:** `100.000` kullanıcı, `100.000` kart, `100.000` şifre, `5.000` yüz, `1.000.000` geçiş logu.
* **Kilit Rölesi:** Dahili 5V röle (`Lock_NC`, `Lock_COM`, `Lock_NO`), harici zil rölesi (`Bell+`, `Bell-`), çıkış butonu (`Button`), Wiegand (`WG_D0`, `WG_D1`), Ethernet (RJ45), DC 12V 1A–2A.
* **Ana Haberleşme Protokolü (Önerilen & Zorunlu):**
  * **Timmy / AiFace WebSocket + JSON (RFC 6455, şifresiz LAN içi):**
  * Cihaz istemci olarak Yerel Sunucuya bağlanır: `ws://<YEREL_SUNUCU_IP>:7788/pub/chat`
  * Cihaz ayarlarında IP ile bağlantı için: **`Domain = No`**, Server IP = `<YEREL_SUNUCU_IP>`, Port = `7788`.
  * *(Not: Cihazın TCP `5005` `FP_CLOCK.ocx` ve HTTP `80` web paneli de açıktır, ancak yeni entegrasyonda yalnızca WebSocket `7788` protokolü kullanılmalıdır.)*

### Kritik Protokol Kuralları ve Tuzaklar (Canlı Testle Doğrulandı — UYULMASI ZORUNLU)

1. **WebSocket Ping KAPALI Olmalıdır:** SC500D standart sunucu WebSocket ping çerçevelerine yanıt vermez; `ping_interval` açık bırakılırsa cihaz her 30–40 saniyede bir kopar (`code=1006`). Sunucuda mutlaka **`ping_interval=None, ping_timeout=None`** (veya eşdeğeri: server-initiated ping kapalı) ayarlanmalıdır.
2. **Geçersiz JSON Virgül Temizliği:** Timmy firmware zaman zaman JSON içinde sondaki virgül (`,]` veya `,}`) üretir. Parse etmeden önce mutlaka `re.sub(r",\s*([}\]])", r"\1", raw_msg)` temizliği uygulanmalıdır.
3. **Kayıt (`reg`) Yanıtı:**
   ```json
   {"ret":"reg","sn":"<SN>","result":true,"cloudtime":"YYYY-MM-DD HH:MM:SS","nosenduser":true,"nosendlog":0}
   ```
   * `cloudtime` cihazın saatini otomatik senkronize eder (saat dilimi olmadan yerel saat).
   * `nosendlog: 0` cihazın çevrimdışı biriktirdiği logları bağlanınca otomatik göndermesini sağlar.
4. **Log Onayı (`sendlog` ACK) Kuralı:**
   * Cihazın gönderdiği loglar Yerel Sunucu veritabanına **kalıcı olarak (commit) yazılmadan** `result: true` dönülmemelidir.
   * Yanıt yalnızca şu 4 alanı içermelidir (eski `logindex` geri döndürülürse bazı firmware sürümlerinde sonsuz tekrar döngüsü oluşabilir):
     ```json
     {"ret":"sendlog","result":true,"cloudtime":"YYYY-MM-DD HH:MM:SS","access":1}
     ```
5. **Çoklu Soket Yarış Durumu (Reconnect Race):** Cihaz yeniden bağlanırken eski soketi kapatmadan yenisini açabilir. `on_close` olayında yalnızca kapanan soket aktif bağlı soketle aynı referanssa (`devices[sn].ws == ws`) cihaz listeden düşürülmelidir.
6. **Geçmiş Log Uzlaştırma (`getalllog`):** Cihaz sayfalama başına 20 kayıt döndürür; `count` toplam kayıt sayısıdır. Sayfalama `to >= count` veya boş kayıt gelene kadar `{"cmd":"getalllog","stn":false}` ile devam ettirilir.

---

## 3. Kesintisiz Çalışma (Offline-First) Kuralları ve 3 Çalışma Modu

Sistem aşağıdaki 3 modun **tamamında** veri kaybetmeden ve kapı erişimini kilitlemeden çalışmalıdır:

| Çalışma Modu | Durum | Kart / NFC & PIN | QR Kod | Mobil Uygulamadan Açma | Geçiş Logları |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Mod 1: Tam Çevrimiçi** | İnternet VAR + Yerel Sunucu AÇIK | Cihaz + Yerel Sunucu anında açar | Yerel Sunucu doğrular (`sendqrcode` → `access:1`), anında açar | Mobil / Kapı NFC Etiketi → Yerel Wi-Fi (`LOCALCTRL v2/v3`) veya Uzak Sunucu (HTTPS/WSS) → SC500D `opendoor` | SC500D → Yerel DB → Uzak Sunucu (anlık) |
| **Mod 2: İnternetsiz Yerel Mod** | İnternet YOK + Yerel Sunucu AÇIK | **Kesintisiz çalışır** | **Kesintisiz çalışır** (Yerel SQLite önbelleği veya imzalı offline QR ile) | Aynı site Wi-Fi'ında hem uygulama butonu hem **kapıdaki pasif NFC etiketi** (`LOCALCTRL v2/v3`, UDP `8765`) ile çalışır; ne internet ne Wi-Fi varsa uygulama otomatik çevrimdışı TOTP QR ekranına düşer | SC500D → Yerel DB (`synced=0` kuyruğa alınır); internet gelince Uzak Sunucuya otomatik aktarılır |
| **Mod 3: Tam Bağımsız Mod** | İnternet YOK + Yerel Sunucu KAPALI | **Kesintisiz çalışır** (Kullanıcı & kartlar SC500D hafızasında kayıtlı olduğu için cihaz kendi doğrular) | Online `sendqrcode` cevap alamaz *(bkz. Kural 4.2)* | Çalışmaz | SC500D dahili 1.000.000 log hafızasında saklanır; Yerel Sunucu açıldığında otomatik aktarılır (`nosendlog:0` + `getalllog`) |

---

## 4. Özellik Bazlı Zorunlu Entegrasyon Kuralları

### 4.1. Kullanıcı ve Kart / NFC Senkronizasyonu (Açılışta Delta Sync & Mod 3 Garantisi)
* **Tek Kaynak Gerçekliği (Single Source of Truth):** Tüm kullanıcı, kart/NFC UID ve PIN kayıtları merkezi olarak `api.gudeteknoloji.com.tr` üzerinden yönetilir (`api.gudeteknoloji.com.tr` → Yerel Sunucu SQLite aynası → SC500D).
* **Tek Yönlü Yetki Akışı (`nosenduser: true`):** Cihaz ekranından kontrolsüz kullanıcı eklenmesi merkez veritabanını bozmamalıdır. Yeni fiziksel kart kaydı gerektiğinde panelde "Kart Okutma Modu" ile gelen UID okunup merkeze kaydedilir, ardından standart senkronizasyonla cihazlara dağıtılır.
* **Kalıcı Flash + Fark (Delta) Senkronizasyonu (Elektrik Kesintisi Koruması — KRİTİK):**
  * Elektrik kesintisi sonrası SC500D ~10 saniyede, güvenlik odasındaki Windows PC ise ~45–90 saniyede açılır. Bu yüzden cihaz her açıldığında hafızası **asla silinmemeli (`cleanuser` yapılmamalı)**; kayıtlar SC500D flash belleğinde kalıcı kalmalıdır.
  * Yerel Sunucu, her kullanıcı kaydında artan bir `version` numarası ve her SC500D cihazı için en son başarıyla gönderilen `synced_version` değerini tutar.
  * SC500D açılıp `{"cmd":"reg", ...}` gönderdiği anda Yerel Sunucu otomatik tetiklenir:
    * **Normal yeniden bağlanma:** Yalnızca `version > device.synced_version` olan eklenmiş, güncellenmiş veya silinmiş kayıtları (`setuserinfo` / `setuserlock` / `deleteuser`) cihaza iter (push eder).
    * **Yeni / boş cihaz değişimi (`devinfo.useduser == 0`):** Yerel SQLite'taki tüm aktif kullanıcıları cihaza otomatik tam senkronizasyonla yükler (arızalı cihaz değişimi ~1 dakika sürer).
  * İnternet kesikken bile kullanıcı aynası Yerel Sunucuda bulunduğu için cihaz kapanıp açıldığında Yerel Sunucudan güncel farkları almaya devam eder.
* **SC500D Komutları:** `setuserinfo` (`backupnum: 11` = kart, `backupnum: 10` = şifre), `setuserlock` (geçerlilik tarih aralığı `starttime` / `endtime`), `deleteuser` (`backupnum: 13` = kullanıcıyı tamamen sil).
* **NFC Donanım Notu:** Modern akıllı telefonlar güvenlik gereği rastgele NFC UID ürettiği ve SC500D ham UID okuduğu için telefonun kart gibi taklit edilerek (HCE) SC500D'ye okutulması **kullanılmaz**. Telefonla NFC üzerinden geçişte ters yön uygulanır: **"Kapıdaki pasif NFC noktasına telefonu dokundur → kapı açılsın"** kuralı (bkz. **Bölüm 4.5**). Fiziksel kart geçişlerinde ise SC500D'nin okuyucu frekansı (125 kHz EM vs 13.56 MHz Mifare) sahada doğrulanıp RFID/Mifare kart/anahtarlık kullanılır.

### 4.2. QR Kod ile Tetikleme (Çevrimiçi ve İnternetsiz)
* SC500D bir QR kod okuduğunda Yerel Sunucuya şu mesajı gönderir:
  ```json
  {"cmd":"sendqrcode","sn":"SC500D R11033","record":"<QR_ICERIGI>"}
  ```
* Yerel Sunucu şu yanıtı döndürür:
  ```json
  {"ret":"sendqrcode","result":true,"access":1,"enrollid":101,"username":"Ahmet Yilmaz","message":"Hosgeldiniz"}
  ```
  (`access: 1` = röleyi çek ve kapıyı aç, `access: 0` = reddet.)
* **İnternetsiz QR Doğrulama Kuralı (Mod 2):**
  * **Yöntem A (Senkronize Liste):** Kalıcı/süreli QR token'ları Yerel Sunucu SQLite tablosunda `(code, user_id, valid_from, valid_to, max_uses, used_count)` şeklinde tutulur; internet yokken Yerel Sunucu buradan onay verir.
  * **Yöntem B (İmzalı Offline QR — Önerilen):** Uzak Sunucu, mobil uygulamaya paylaşılan bir gizli anahtar (`HMAC-SHA256`) ile imzalanmış, son kullanma tarihli kompakt QR üretir (ör. `GUDE|uid|exp_unix|hmac8`). İnternet kesik olsa bile Yerel Sunucu aynı gizli anahtarla imzayı ve süreyi doğrulayıp kapıyı açar; `replay` saldırılarını önlemek için kullanılan token/nonce'u lokal DB'ye işler.
* **Yerel Sunucu Kapalıyken (Mod 3) Sınır:** `sendqrcode` komutu sunucudan `access: 1` yanıtı beklediği için Yerel Sunucu kapalıyken çalışmaz. Bu durumda kullanıcılar cihaza senkronize edilmiş **Kart/NFC veya PIN** ile kesintisiz geçiş yapar. *(Eğer donanım/firmware yerel statik QR eşleştirme destekliyorsa saha testinde doğrulanıp eklenebilir.)*

### 4.3. Cep Telefonu Uygulamasından Tetikleme ve Mevcut Sistemle Birlikte Çalışma
* SC500D, sistemde **ESP32-C3 röle kontrolcüsüyle aynı soyut "Kapı Cihazı (DoorDevice)" arayüzü** altında modellenmelidir:
  * `device_type`: `"esp32_c3"` | `"sc500d"`
  * Ortak komut: `open_door(device_id, door_num=1, triggered_by, reason)`
* **Uzaktan Açma Akışı (Statik IP / Port Yönlendirme Olmadan):**
  1. Yerel Sunucu, `api.gudeteknoloji.com.tr` adresine **dışa doğru (outbound) kalıcı WSS (WebSocket over TLS)** bağlantısı açar ve cihaz kimliği/API anahtarı ile doğrulanır.
  2. Mobil uygulama (veya ANPR plaka tanıma modülü) kapı açma isteği gönderdiğinde, Uzak Sunucu bu açık WSS tüneli üzerinden Yerel Sunucuya `open_door` komutunu iletir.
  3. Yerel Sunucu, hedef cihaz `sc500d` ise `{"cmd":"opendoor","doornum":1}` (veya `{"cmd":"opendoor"}`) paketini yerel WebSocket'ten yollar; hedef `esp32_c3` ise mevcut ESP32-C3 protokolünü tetikler.
  4. Uzaktan açma olayı da log olarak kaydedilir (`source: "mobile_app"` veya `"anpr_plate"`).

### 4.4. Log Kayıt, Kuyruklama ve Tekilleştirme (Zero Data Loss & Idempotency)
* **Yerel Sunucu Kuyruğu:** SC500D'den gelen her `sendlog` ve `sendqrcode` olayı önce Yerel Sunucunun **SQLite (WAL modu aktif)** veritabanına `synced = 0` olarak yazılır.
* **Tekilleştirme Anahtarı (Idempotency Key):** Cihaz bağlantısı kopup yeniden geldiğinde aynı kaydın iki kez işlenmemesi için her log kaydı benzersiz bir anahtar ile tekilleştirilmelidir:
  ```text
  event_uid = SHA256(device_sn + "|" + enrollid + "|" + event_time + "|" + mode + "|" + event + "|" + qr_record)
  ```
  Hem Yerel Sunucuda hem de `api.gudeteknoloji.com.tr` tarafında `event_uid` üzerinde `UNIQUE` kısıtı bulunmalıdır.
* **Uzak Sunucuya Senkronizasyon İşçisi (Background Sync Worker):**
  * Arka planda çalışan bir görev, `synced = 0` olan kayıtları toplu (batch, ör. 50'şer kayıt) olarak `POST https://api.gudeteknoloji.com.tr/...` uç noktasına gönderir.
  * İnternet yoksa üstel geri çekilme (exponential backoff: 5s → 15s → 30s → 60s) ile bekler, internet geldiği anda kaldığı yerden gönderip `synced = 1` işaretler.
* **Periyodik Uzlaştırma (Reconciliation):** Yerel Sunucu kapalı kaldıktan sonra tekrar açıldığında (Mod 3 → Mod 1/2 geçişi), SC500D'nin otomatik `sendlog` itmesine ek olarak günde en az bir kez veya yeniden bağlanmada `getalllog` (son 24 saat) ile eksik kayıt kontrolü yapılmalıdır.

### 4.5. Pasif NFC Etiketi ile Kapı Açma ("Kapıdaki NFC Noktasına Telefonu Dokundur → Kapı Açılsın")

#### 1. Temel Kural ve Neden Ters Yön?
* Telefonun kart taklidi yapıp SC500D'ye okutulması (**HCE / sabit UID emülasyonu**) **kullanılmaz**:
  * Standart SC500D firmware'i yalnızca ham **ISO 14443-3A UID (CSN)** okur; telefonların NFC kontrolcü firmware'i ise gizlilik gereği her dokunuşta rastgele UID (`08 XX XX XX`) üretir ve root olmayan uygulamalar bunu sabitleyemez.
  * Ayrıca Apple iOS, **Türkiye'de** 3. parti uygulamalara NFC kart taklidi (`CardSession` / HCE) izni vermemektedir.
* Bunun yerine yön tersine çevrilir: **kapı kasasına / SC500D yanına pilsiz, pasif bir NFC etiketi (`NTAG213` / `NTAG215`)** yapıştırılır ve **telefon bu etiketi okur**. Bu yöntem **Android** ve **iPhone (XS ve üzeri)** cihazlarda ek donanım veya özel Apple/Google izni gerektirmeden çalışır.

#### 2. Etiket Veri Sözleşmesi ve Güvenlik (Sıfır Sır Prensibi)
* Etiket hiçbir **şifre, token, kullanıcı ID veya yetki taşımaz**. Bu nedenle etiketin kopyalanması güvenlik açığı oluşturmaz; geçiş yetkisi yalnızca kullanıcının telefonundaki oturum, sunucu izni ve yerel anahtar (`user_key` / `local_control_token`) üzerindedir.
* Standart **NDEF URI** kaydı (iOS Universal Link / Android App Link):
  ```text
  https://api.gudeteknoloji.com.tr/nfc/door?s=<site_code>&d=<door_id>&u=<local_uid>
  ```
  *(Android için ek NDEF AAR — Android Application Record: `tr.com.gudeteknoloji.siteyonetim`)*
* Etiket yazılıp doğrulama okuması yapıldıktan sonra **kalıcı salt-okunur (`write-lock` / `makeReadOnly`)** olarak kilitlenmelidir; böylece kötü niyetli kişilerin etiket üzerine sahte bağlantı yazması engellenir.

#### 3. Dokundurma Anı Çalışma Akışı (Öncelik Sırası)
1. Sakin telefonunu kapıdaki NFC etiketine dokundurur → işletim sistemi uygulamayı doğrudan hedef kapı parametreleriyle (`s`, `d`, `u`) uyandırır.
2. Uygulama aktif oturumu ve ilgili kapıya erişim yetkisini kontrol eder; yanlışlıkla çift tetiklemeyi önlemek için **3–5 sn debounce** uygular.
3. **Yol 1 (Birincil Hızlı Yol — İnternet Gerekmez):** Telefon site Wi-Fi ağına bağlıysa `LOCALCTRL v2/v3` (UDP `8765`, Android'de `bindToWifi`) ile Yerel Sunucuya (Bridge) veya SmartKeyPass'a imzalı açma paketi gönderir (~150 ms) → SC500D `opendoor`.
4. **Yol 2 (İnternet Varsa):** Yerel yol yanıt vermezse veya telefon mobil verideyse mevcut HTTPS kapı açma API'sine gider → Uzak Sunucu → SmartKeyPass (MQTT) veya Bridge (WSS) → `opendoor`.
5. **Yol 3 (Tam Çevrimdışı Yedek — Ne İnternet Ne Site Wi-Fi Var):** Uygulama hata mesajıyla kullanıcıyı bekletmek yerine **otomatik olarak çevrimdışı 30 sn'lik TOTP QR ekranına** geçer; sakin QR'ı SC500D kamerasına okutup geçer.
6. Geçiş logları kaynak bazında ayrı etiketlenir: `nfc_tap_local` (yerel Wi-Fi/LOCALCTRL) ve `nfc_tap_remote` (HTTPS/uzak sunucu).

#### 4. İş Akış Aşamaları (6 Aşamalı Uygulama Planı)
1. **Aşama 1 — Etiket Sözleşmesi ve Domain Doğrulama:** NDEF URI formatını sabitle; sunucuda `/.well-known/assetlinks.json` (Android App Links) ve `/.well-known/apple-app-site-association` (iOS Universal Links) dosyalarını yayınla; uygulama kurulu olmayan telefonda linkin bilgi/indirme sayfasına düşmesini sağla.
2. **Aşama 2 — Yönetici / Kurulumcu Etiket Yazma Aracı:** Mevcut `lib/services/nfc_card_reader_service.dart` altyapısının yanına yalnızca Yönetici / Süper Kullanıcıya açık *"Kapı NFC Etiketi Yaz"* akışı ekle: kapı seç → NDEF URI (+ Android AAR) yaz → doğrulama okuması yap → kullanıcı onayıyla kalıcı salt-okunur kilitle (`makeReadOnly`).
3. **Aşama 3 — Mobil Uygulama Deep Link ve Otomatik Tetikleme:** Android `AndroidManifest.xml` (`autoVerify="true"` intent-filter) ve iOS `Info.plist` / Associated Domains yapılandır; uygulama kapalı, arka planda veya ön planda iken gelen NFC linkini yakala; 3–5 sn debounce, `LOCALCTRL v2/v3 → HTTPS → otomatik TOTP QR` düşüş sırası ve titreşim/görsel geri bildirim uygula.
4. **Aşama 4 — Sunucu ve Bridge Log Desteği:** Mevcut kapı açma API ucuna geriye uyumlu opsiyonel `trigger_source: "nfc_tap"` alanı ekle; bridge yerel açma loglarında `sc500_nfc_tap_local` / `sc500_nfc_tap_remote` ayrımını kaydet.
5. **Aşama 5 — Saha Fiziksel Montaj Standardı:** Metal kapı kasaları için **Anti-Metal (on-metal) `NTAG213` / `NTAG215`** etiket kullan; RF alan çakışmasını önlemek için etiketi SC500D'nin kendi 13.56 MHz RFID okuyucu bobininden **en az 5–8 cm uzağa** monte et; üzerine belirgin *"Telefonu Dokundur (NFC)"* işareti koy.
6. **Aşama 6 — Saha Kabul Testleri:** Android (ekran açık; uygulama kapalı/arka planda/ön planda), iPhone XS+ (arka plan etiket okuma), Mod 1 (internet var), Mod 2 (internet kesik + site Wi-Fi), Tam Çevrimdışı (Wi-Fi ve mobil veri kapalı → TOTP QR ekranına otomatik geçiş), yetkisiz kullanıcı reddi ve kopyalanmış etiket reddi testlerini geçirip `SAHA_KONTROL_LISTESI.md` dosyasına işle.

---

## 5. Güvenlik, Ağ ve İşletim Kuralları

1. **Windows Güvenlik Duvarı:** Yerel Sunucuda yalnızca yerel ağ (Private/LAN subnet) için TCP `7788` (SC500D) portu açılmalıdır; `7788` kesinlikle internete (WAN) açılmamalıdır.
2. **Uzak Sunucu İletişimi:** Yerel Sunucu ↔ `api.gudeteknoloji.com.tr` trafiği mutlaka **HTTPS / WSS (TLS)** ve site/kurulum bazlı **Bearer Token / API Key** ile şifreli ve yetkili olmalıdır.
3. **Sabit Yerel IP:** Güvenlik odasındaki Yerel Sunucuya ve SC500D'ye modem/router üzerinden **DHCP Reservation (Statik LAN IP)** verilmelidir (IP değişirse SC500D sunucuyu bulamaz).
4. **Windows Servisi ve Otomatik Kurtarma:** Yerel Sunucu yazılımı NSSM veya native Windows Service olarak kurulmalı; PC elektrik kesintisinden sonra açıldığında kullanıcı oturum açmasa bile servis otomatik başlamalıdır.
5. **Saat Senkronizasyonu:** SC500D'nin dahili saati kayabildiği için her `reg` olayında ve günlük periyotla `settime` gönderilerek cihaz saati Yerel Sunucu saatiyle (`UTC+3`) eşitlenmelidir.

---

## 6. Diğer Yapay Zeka Asistanları İçin Uygulama Kısıtları (DO / DON'T)

* **YAP (DO):**
  * Tüm SC500D haberleşmesini mevcut orijinal firmware (`ai518_f40v_v2.20`) üzerinden **WebSocket `7788` JSON protokolü** ile kur.
  * Yerel Sunucuyu **offline-first** tasarla: SQLite WAL veritabanı, `synced` kuyruğu, `event_uid` idempotency, imzalı offline QR doğrulama.
  * SC500D WebSocket sunucusunda **sunucu taraflı ping'i kapat** (`ping_interval=None`) ve JSON trailing comma temizliği yap.
  * Yetkili kullanıcı ve kart/NFC verilerini mutlaka SC500D hafızasına (`setuserinfo`) senkronize et ki Yerel Sunucu kapansa bile kart/PIN çalışmaya devam etsin.
  * SC500D'yi, mevcut ESP32-C3 ve ANPR plaka tanıma sistemiyle ortak bir `DoorController` / `AccessEvent` arayüzü arkasına soyutla.
  * Telefonla NFC geçişi için kapıya pasif **NTAG213/215** etiket (sıfır sır, NDEF URI, salt-okunur kilitli) + telefon okuma (`LOCALCTRL v2/v3 → HTTPS → TOTP QR`) akışını kullan (Bölüm 4.5).
* **YAPMA (DON'T):**
  * SC500D'ye telefonu kart gibi okutmaya (HCE / sabit UID taklidi) çalışma — SC500D ham UID okur, telefon rastgele UID üretir ve Apple iOS Türkiye'de HCE'ye izin vermez.
  * SC500D'ye özel Linux firmware yazmaya veya orijinal firmware'i değiştirmeye çalışma.
  * SC500D'yi doğrudan uzak sunucuya (`api.gudeteknoloji.com.tr`) bağlayıp Yerel Sunucuyu devreden çıkarma (internet kesilince QR ve yerel kontrol bozulur).
  * Eski 32-bit Windows `FP_CLOCK.ocx` (port `5005`) kütüphanesini ana üretim protokolü olarak kullanma (canlı QR akışı desteklemez ve Windows/x86 bağımlıdır).
  * SC500D'nin dahili kullanıcı hafızasını her açılışta temizleyip (`cleanuser`) baştan yüklemeye çalışma — elektrik kesintisinde PC açılana kadar kapı kilitli kalır; daima `sync_version` tabanlı delta senkronizasyon kullan.
  * `sendlog` kayıtlarını diske commit etmeden cihaza `result: true` ACK dönme.
  * `sendlog` ACK yanıtında `logindex` alanını geri yansıtma (bazı firmware sürümlerinde sonsuz tekrar döngüsüne neden olur).

---

## 7. Flutter Entegrasyon ve Yerel Köprü API Özeti

Yerel köprü (`kapi_qr/sc500_server`) Flutter (Android, iOS, Web, Windows Desktop) istemcileri için aşağıdaki hazır standartları sağlar:

* **CORS & HTTP Metotları:** Tüm `/api/*` yanıtlarında CORS başlıkları, `OPTIONS` (204) preflight ve `GET/POST/PUT/PATCH/DELETE` desteği aktiftir.
* **Tip Güvenliği (Dart Null-Safety):** Tüm boolean alanlar (`online`, `enabled`, `deleted`, `qr_enabled`, `has_photo`, `has_card`, `has_pin`, `active`, `synced`) gerçek JSON `bool` döner; tüm `/api/*` hataları daima yapılandırılmış JSON (`{"ok": false, "error": "...", "code": "..."}`) olarak döner.
* **Temel REST + Canlı Akış Uçları:**
  * `GET /api/health` — Bağlantı ve online cihaz kontrolü (her zaman açık).
  * `GET /api/devices`, `GET /api/users`, `GET /api/users/detail?enrollid=...`, `GET /api/qrcodes`, `GET /api/events?limit=50&enrollid=...&kind=...&since_id=...`
  * `GET /api/stream` — Gerçek zamanlı Server-Sent Events (SSE) olay akışı (`event: access_event`, 15 sn keepalive).
  * `GET /api/qr/png?text=...&scale=8` — Flutter `Image.network` uyumlu native PNG QR üretimi.
  * `POST /api/opendoor` — Kapı rölesi tetikleme.
* **İnternetsiz 30 Saniyelik Dinamik QR (TOTP-HMAC):** `GUDE30|<enrollid>|<floor(unix_sec/30)>|<HMAC_SHA256_12>` formatı hem Python (`qr_auth.py`) hem saf Dart (`flutter_sdk/gude_offline_qr.dart`) tarafında bit-bit eşleşir.
* **Opsiyonel Yerel API Koruması:** `config.json` içinde `local_api_key` tanımlanırsa `/api/*` istekleri `Authorization: Bearer <KEY>`, `X-Api-Key: <KEY>` veya `?api_key=<KEY>` ile doğrulanır.
* **Hazır Dart SDK:** `kapi_qr/sc500_server/flutter_sdk/` (`models.dart`, `gude_sc500_client.dart`, `gude_offline_qr.dart`, `FLUTTER_ENTEGRASYON.md`).

---

## 8. Uygulanan Protokoller ve Saha Güvenliği Özeti (F1–F6)

Bu bölümdeki tüm protokoller ve güvenlik önlemleri repoda uygulanmış ve çapraz dil testleriyle doğrulanmıştır:

- **Uzak Köprü Sözleşmesi (F1/F2):** WSS yerine Nginx değişikliği gerektirmeyen **HTTPS Long-Polling** (`GET /bridge/v1/commands/wait?timeout=25`) kullanılır. Fiziksel kart verisi sunucudaki `access_cards` tablosundan tek kaynak olarak senkronize edilir. Windows üzerinde `api_token` otomatik **DPAPI** ile şifrelenir (`dpapi_store.py`). `remote_enabled=true` iken yerel panel kullanıcı düzenlemesi salt-okunurdur (`403 REMOTE_MANAGED`).
- **Kişiye Özel Dinamik QR — `GQ1` (F3):** `GQ1|<site_code>|<enrollid>|<step>|<hmac16>` biçimi (30 sn dilim, ±1 dilim tolerans, `(enrollid, step)` tek kullanımlık replay koruması). Ortak test vektörü: `kapi_qr/test_vectors/gq1.json`. Site geneli eski anahtar varsayılan kapalıdır (`legacy_shared_qr_enabled=false`).
- **Yerel Uygulama Açma — `LOCALCTRL_V2` & `LOCALCTRL_V3` (F4/F4b):** Köprü UDP `8765` üzerinde hem v2 (eski uygulamalar) hem v3 (`LCv3-user|` türetilmiş `user_key`, `open3|` imzası, `revoked_users` iptal listesi, `user_revoked` hatası) destekler. Şartname: `kapi_qr/LOCALCTRL_V3.md`, ortak test vektörü: `kapi_qr/test_vectors/localctrl_v3.json`. Geçiş tamamlandığında `local_ctrl_accept_v2: false` yapılabilir.
- **Pasif NFC Etiketi (F4c):** `NTAG213/215` üzerinde sıfır sırlı `https://api.gudeteknoloji.com.tr/nfc/door?s=&d=&u=` (+ Android AAR, `makeReadOnly`). Düşüş sırası: `LOCALCTRL v2/v3` → `HTTPS` → çevrimdışı `Sc500QrView` TOTP QR. Kaynak etiketleri: `sc500_nfc_tap_local` / `sc500_nfc_tap_remote`.
- **Uzaktan Açma Yönlendirmesi (F5):** Kapıda SmartKeyPass çevrimiçiyse yalnız MQTT (çift pulse yok); değilse ve SC500D varsa Long-Polling (`503 BRIDGE_OFFLINE`).
- **Saha Dayanıklılığı ve Güvenlik (F6):** `allowed_devices` SN+IP izin listesi (`4003` + `security_rejected`), `local_api_key` boşken panelin yalnız `127.0.0.1`'de dinlemesi, CORS allowlist, konsol/log maskeleme (`log_redact.py`), NSSM 5 sn otomatik yeniden başlatmalı Windows servisi (`install_service_nssm.ps1`) ve kurulum kılavuzu (`kapi_qr/SAHA_KURULUM.md`).
