# Kapsamlı Mantık, Güvenlik ve Akış Denetim Raporu v2 (Commit `2602997a` Sonrası)

**Tarih:** 31.12.2026 15:25  
**Kapsam:** ESP32 Cihaz Yazılımları (`cihaz_kontrol/`), Python SC500D Yerel Köprü (`kapi_qr/sc500_server/`), Node.js Sunucu & Servisler (`server/src/`), Flutter & Android Uygulaması (`lib/`, `android/`)  
**Canlı Durum:** VPS `kapi-api` (`TS=20261231_150642`), `ev-api` (47 gün kesintisiz, dokunulmadı), Pilot Site `3183983743` (`SARDANE SİTESİ 1`), `SC500D R11033`.

---

## 0. Özet Tablo

| Katman | Kritik | Yüksek | Orta | Düşük |
|---|---:|---:|---:|---:|
| 1. ESP32 Cihaz Yazılımları (`cihaz_kontrol/`) | 1 | 1 | 1 | 3 |
| 2. Python Yerel Köprü (`kapi_qr/sc500_server/`) | 1 | 5 | 6 | 4 |
| 3. Node.js Sunucu & Servisler (`server/src/`) | 0 | 7 | 3 | 4 |
| 4. Flutter & Android (`lib/`, `android/`) | 1 | 5 | 6 | 1 |
| **TOPLAM** | **3** | **18** | **16** | **12** |

### Doğrulanan Sağlam Alanlar (Sıfır Regresyon)
- **LOCALCTRL_V2/V3 uyumu:** ESP32 ↔ Flutter ↔ Python köprü HMAC mesaj formatları, KAT vektörleri, 10 sn challenge rotasyonu, 3 sn çift-paket baskılama ve ESP32'nin saf v2 kalması doğrulandı.
- **Röle & Çift Tetik Koruması:** `esp_timer` bırakma, 2.5 sn `portMUX_TYPE` debounce, MQTT `request_id` tekilleştirme ve 60 sn yaş sınırı sağlıklı.
- **GM60 QR & Offline Log:** 512 B taşma reddi, `request_id` eşleşmesi, atomik dosya sıkıştırma ve ack-tabanlı silme sağlıklı.
- **SC500D Çekirdek:** Pre-`reg` WS `4003` reddi, `GQ1` tek kullanımlık replay + `max_uses`, UTC↔yerel dönüşümü, HTTP `400` karantina kuyruğu, Long-Polling `wokeDuringClaim`, `/nfc/door` CSP + XSS koruması doğrulandı.
- **Canlı ESP32 & `ev-api` izolasyonu:** `door_service.js`, `door_access_policy.js`, `mqtt_bridge.js`, `MainActivity.kt` dokunulmadı.

---

## 1. Kritik Bulgular (3)

1. **`[ESP32-C1]` OTA Ed25519 İmza Doğrulaması Fail-Open + Downgrade Atlatma + Derleme Kapısı Kapalı**
   - Dosyalar: `cihaz_kontrol/include/ota_public_key.h:31-34`, `cihaz_kontrol/include/ota_guncelleme.h:575,819-893`, `cihaz_kontrol/tools/ota_anahtar_kontrol_pio.py:54-60`
   - Kök neden: `OTA_IMZA_GENEL_ANAHTAR` yer tutucu durumdayken `ota_guncelleme.h` imza doğrulamasını atlayıp yalnız SHA-256 ile OTA kabul ediyor; `allow_downgrade: true` imzasız sürüm düşürmeye izin veriyor; `ota_anahtar_kontrol_pio.py` kapıları `pass` yapılmış.
   - **Sahadaki cihaz notu:** Mevcut sahadaki cihazlar şu an çalışan sürümdedir. Gerçek Ed25519 açık anahtarı (özel anahtar depo dışında tutularak) üretilmeden derleme/yayın yapılmamalı; `ota_guncelleme.h` ve `ota_anahtar_kontrol_pio.py` fail-closed geri yüklenmelidir.

2. **`[BRIDGE-C1]` (Paket 1 Regresyonu) Yerel Panelden "Kaydet & Canlı Uygula" `api_token` ve `offline_qr_secret` Değerlerini Siliyor**
   - Dosyalar: `kapi_qr/sc500_server/dashboard.py:310-347, 678-695`, `static/js/remote.js:48-119`
   - Kök neden: Maskelenen sırlar formda boş geldiği için kaydetme isteği `""` gönderip `config.json`'u eziyor; `testRemoteConnection()` hâlâ `res.ws` okuyor (`res.claim` olmalı).

3. **`[APP/SRV-C1]` Yönetici / Süper Kullanıcı Yapı Ekranında (`getSiteStructure`) SC500D Kapılar "Cihaz Yok" Görünüyor & NFC `&u=` Eksik Yazılıyor**
   - Dosyalar: `server/src/services/site_service.js:935-951`, `lib/ui/widgets/admin_door_status_card.dart:232-236`, `lib/ui/views/nfc_door_tag_writer_view.dart:49-56`
   - Kök neden: `getSiteStructure()` `enrichDoorsWithSc500Status(doors)` çağırmadığı için yöneticiler SC500D-only kapıları cihazsız görüyor ve `NfcDoorTagWriterView` etiketi `&u=<local_uid>` olmadan kalıcı kilitliyor.

---

## 2. Yüksek Öncelikli Bulgular (18)

### ESP32 Cihaz Yazılımı (1)
- **`[ESP32-H1]`** `ota_guncelleme.h:400-416,757`, `mqtt_baglanti.h:38`: `otaReadManifest()` MQTT TLS açıkken ikinci `WiFiClientSecure` oturumu açıyor (C3 heap riski) ve 5 sn keepalive ile bağlantı kopabiliyor.

### Python Yerel Köprü (5)
- **`[BRIDGE-H1]`** `dashboard.py:638-660`, `static/js/user_modal.js:139-157`: Kullanıcı düzenlerken maskelenmiş `"****XXXX"` `card_no` üzerine yazılıp `pin` siliniyor.
- **`[BRIDGE-H2]`** `dashboard.py:466-475`: `GET /api/device/users?details=1` ham `card_no` ve düz metin `pin` döndürüyor.
- **`[BRIDGE-H3]`** `dashboard.py:175-184`: `_read_json()` boş gövdede `Content-Type` kontrolünü atlıyor ve `Origin` doğrulanmıyor (localhost CSRF ile `/api/opendoor`).
- **`[BRIDGE-H4]`** `sc500_ws.py:505-528`: Kart iptali `deleteuser(backupnum=11)` timeout hatasını yutuyor; PIN iptali `deleteuser(backupnum=10)` eksik.
- **`[BRIDGE-H5]`** `dpapi_store.py:24-62`, `config.py:86-93`, `install_service_nssm.ps1`, `install_autostart.ps1`: Eski `CurrentUser` `dpapi:` blobları `LocalMachine`'e göç etmiyor ve `config.json` için NTFS ACL kısıtı eksik.

### Node.js Sunucu & Servisler (7)
- **`[SRV-H1]`** `maintenance_service.js:116-124`: `sc500_bridge_events` tablosunda `created_at` yok (`received_at` olmalı); `42703` hatası iki temizliği de iptal ediyor.
- **`[SRV-H2]`** `door_log_service.js:398-438`, `sc500_access_service.js:285-301`: `RECONCILE_LOCAL_OPEN_SQL` `LOCALCTRL_V3` (`user_code` dolu) ve `sc500_nfc_tap_local` satırlarını birleştiremediği için çift log bırakıyor.
- **`[SRV-H3]`** `device_service.js:313-369`, `admin_routes.js:499-692`, `people_service.js:1326-1756`, `door_service.js:781`: Admin pasifleştirme/kalıcı silme, `local_udp` kapatma, yönetici çıkarma, kapı silme ve daire dışı personel pasifleştirme SC500D iptal/rotasyonu yapmıyor.
- **`[SRV-H4]`** `module_service.js:287-289`, `sc500_access_service.js:114`: `sc500_access` kapatıldığında `authenticateBridge` köprüyü `403` ile kesip temizleme/rotasyon verisini çekmesini engelliyor.
- **`[SRV-H5]`** `sc500_access_service.js:613-622`: `upsertBridgeDevice` `ON CONFLICT DO UPDATE SET enabled = TRUE` ile süper kullanıcının kapattığı `door_control`'ü yeniden açabiliyor.
- **`[SRV-H6]`** `account_deletion_service.js:863-871`, `people_records.js:88-96`, `credential_revocation.js:28-37`: `SAVEPOINT` eksikliği (`25P02`) + `site_people` vs `sc500_enroll` AB-BA deadlock (`40P01`).
- **`[SRV-H7]`** `sc500_access_service.js:793-806`: `GET /app/sc500/credentials` `module_door_control`, `feature_qr_enabled` ve `qr_entry_active` kontrolü yapmıyor.

### Flutter & Android (5)
- **`[APP-H1]`** `individual_home_view.dart:178-190, 837-839`: `_requireOnlineDoor` ve `onlineDoorCount` SC500D kapıları yok sayıyor; SC500D QR düğmesi eksik.
- **`[APP-H2]`** `NfcReaderBridge.kt:253-318`: `formatable.format(msg)` sonrası aynı `Tag` nesnesinde `Ndef.get(tag)` her zaman `null` dönüyor.
- **`[APP-H3]`** `auth_service.dart:4283-4339`: `handleNfcDoorTap` soğuk/arka plan açılışta canlı beacon yoksa aktif UDP keşfini atlıyor; geofence `403` yeniden denemesi eksik.
- **`[APP-H4]`** `auth_service.dart:356-380, 3494-3519`, `app.dart:159-168`: Çıkış/hesap değişiminde uçuş halindeki SC500/yerel anahtar yanıtı yarış koşulu.
- **`[APP-H5]`** `home_page.dart:2953-2964`, `resident_door_remote_card.dart:407-467`: Çevrimdışı soğuk açılışta `_doorControlDoor == null` kaldığı için manuel `Sc500QrView` girişi yok.

---

## 3. Orta ve Düşük Bulgular (16 Orta, 12 Düşük)

- **Python Köprü (Orta #7–#12, Düşük #13–#16):** `POST /api/command` uzak modda `opendoor`/`setdevlock`/`cleanlogphoto` engeli; `get_user_access_stats()` ve `#logKindFilter` yeni `kind` değerleri; `compute_event_uid()` içine `kind` eklenmesi; boş `sn` `reg`, yeniden `reg` oturum sızıntısı ve `_post_reg_tasks` kilidi/iptali; eski `GUDE` silinmiş kullanıcı engeli, `GUDE30` replay koruması ve `/api/qr/sign` kilidi; sayfalama `try...finally` sync + `security_warnings` UI bandı; `get_user_events()` sıralaması; CSV/detail QR maskelemesi; `pin` baştaki sıfır korunumu; `qr.js`/`users.js` `res.ok` kontrolü; `local_ctrl_v2.py` HMAC-sonrası iptal kontrolü.
- **Node.js Sunucu (Orta #8–#10, Düşük #11):** `GET /bridge/v1/commands/wait` `res.on('close')`; KVKK hesap silmede `to_regclass('public.sc500_enrollments')` + `COALESCE(revoked_at, NOW())` + `done.siteCodes`; askıya alınan daire sakini (`toggleApartmentMemberStatus`) SC500D iptali; `sc500_access_commands.js` `404 COMMAND_NOT_FOUND` + `status IN ('pending','running')`; `getSc500LocalControlForDoor` sıralaması; `upsertBridgeDevice`/`createOrEnsureEnrollment` `sync_now` ve rotasyon audit kaydı.
- **Flutter (Orta #7–#12, Düşük #13):** `DoorCard`, `VoiceDoorService`, `DoorWidgetService` SC500D desteği; hibrit kapı `localControlCandidateUids`; `LocalDoorService` `access.proto == 3` + `_withWifiBound` yarış düzeltmesi; `_tryOpenDoorLocally` `revoked` önbellek temizliği; `Sc500QrView` iptal edilen QR'ı gizleme; `AdminDoorStatusCard` `"SC500D Köprüsü"` etiketi.
- **ESP32 (Orta M3, Düşük L1–L3):** `ota_check` `dagit` varsayılanı ve boot jitter; `roleManuelSeviye(HIGH)` `esp_timer_stop` sırası; `mqttPublishState()` `yerelKontrolKullanilabilirMi()`; `ota_success` sonrası `client.loop()`/`client.disconnect()`.
