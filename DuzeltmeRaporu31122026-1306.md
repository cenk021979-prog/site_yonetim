# Düzeltme Raporu — SC500D Entegrasyon Mantık, Güvenlik ve Akış Denetimi

- **Tarih:** 2026-12-31 13:06 (+03:00)
- **Kapsam:** Node.js Sunucu (`site_yonetim/server`), Python Yerel Köprü (`kapi_qr/sc500_server`), Flutter Mobil & Android/iOS (`site_yonetim/lib`, `android`, `ios`)
- **Yöntem:** Üç katmanda salt-okunur kaynak kod incelemesi ve canlı sözleşme çapraz kontrolü

## Özet Tablo

| Katman | Kritik | Yüksek | Orta | Düşük |
| :--- | :---: | :---: | :---: | :---: |
| Node.js Sunucu (`server/src`) | 4 | 6 | 5 | 2 |
| Python Yerel Köprü (`kapi_qr/sc500_server`) | 5 | 9 | 7 | 4 |
| Flutter Mobil & Android/iOS (`lib/`, `android/`, `ios/`) | 5 | 4 | 4 | 0 |
| **Toplam** | **14** | **19** | **16** | **6** |

> **Canlı Sistem Regresyon Durumu (`ESP32 / SmartKeyPass / ev-api`):** **TEMİZ.** `sc500_access` platformda varsayılan `false` olduğunda mevcut `door_service.js`, `mqtt_bridge.js` ve ESP32 kapı yolları etkilenmez. `POST /app/doors/:id/open` çift darbe (double-pulse) üretmez; `local_token_service.js` SC500D anahtar döndürmeyi ayrı `try/catch` içinde izole eder; `sc500_access_schema.js` tamamen eklemelidir. `sc500_access` açıkken yalnız iki küçük yan etki vardır: hibrit kapıda ESP32 + köprü ikisi de çevrimdışıysa `409 DEVICE_OFFLINE` yerine `503 BRIDGE_OFFLINE` döner; ESP32-only kapıya `trigger_source: "nfc_tap"` gönderilirse `trigger_type: "sc500_nfc_tap_remote"` yazılır.

---

## 1. Node.js Sunucu (`site_yonetim/server`)

### Kritik (4)

#### S-C1. Yalnız SC500D olan siteler `door_control` modül kontrollerinde tamamen kilitleniyor
- **Dosyalar:** `server/src/modules/catalog.js:41-49`, `server/src/services/door_service.js:250-258, 358, 365, 412, 419`, `server/src/routes/app_doors_routes.js:119-125, 146, 221`, `server/src/services/door_access_policy.js:74-81`, `server/src/modules/sc500_access_service.js:488-553`
- **Sorun:** `door_control` varsayılan olarak `false` ve yalnız ESP32 cihaz atandığında otomatik açılıyor. `upsertBridgeDevice`, `door_control`'ü açmıyor ve `listAccessibleDoorsForUser` yalnız `module_code = 'door_control'` kontrol ediyor.
- **Üreme Senaryosu:** `sc500_access = TRUE`, `door_control = FALSE` olan sitede SC500D kapı bağlandığında `GET /app/my-doors` boş (`[]`) döner, `POST /app/doors/:id/open` `403 MODULE_DISABLED` verir, `GET /app/doors/:id/status` yerel anahtarları (`token`, `user_key`) keser. Buna karşılık `GET /app/sc500/credentials` aynı kapı için TOTP QR sırrı dağıtmaya devam eder.
- **Çözüm:** Kapı erişim modül uygunluğunu `(door_control OR sc500_access)` olarak değerlendirin veya `sc500_access` açılırken/cihaz bağlanırken `door_control`'ü zorunlu kılıp otomatik etkinleştirin (`plate_recognition` deseninde olduğu gibi).

#### S-C2. Kullanıcı / kişi / üyelik / hesap silme akışlarında `sc500_enrollments` ve `access_cards` hiç iptal edilmiyor (`revoked_users` hep boş)
- **Dosyalar:** `server/src/modules/sc500_access_service.js:299-316`, `server/src/modules/sc500_access_routes.js:173-220`, `server/src/modules/people_records.js:35-83`, `server/src/modules/people_service.js:760-786, 1296-1325`, `server/src/services/membership_service.js:2099-2142, 2199-2263, 2320-2361`, `server/src/modules/apartment_mgmt_service.js:980-1025, 1138-1186`, `server/src/modules/residency_termination_service.js:450-550`, `server/src/modules/account_deletion_service.js:685-880`, `server/src/modules/credential_revocation.js:16-32`
- **Sorun:** `server/src` içinde hiçbir kod yolu `sc500_enrollments.is_active = FALSE` yapmıyor ve `access_cards` iptal etmiyor. Ayrıca `sc500_access_routes.js`'de `enrollments` için `GET`/`PATCH`/`POST .../revoke` ucu yok.
- **Üreme Senaryosu:** Sakin pasife alınır, daire/üyelik sonlandırılır veya KVKK hesap silme çalıştırılır. `sc500_enrollments` ve `access_cards` aktif kalır; sakin çevrimdışı `GQ1` QR, RFID kart ve `LOCALCTRL_V3` ile kapıyı açmaya devam eder. `revoked_users` hep `[]` döner. CRM-only (`user_code IS NULL`) kişilerde `rotateTokensForSite` de atlanır. Hesap silmede `users` tombstone edildiği için `ON DELETE SET NULL` tetiklenmez; `sc500_enrollments` (`user_code`, `display_name`, `totp_secret_enc`) ve `sc500_bridge_events` / `sc500_bridge_commands` anonimleştirilmez.
- **Çözüm:** `pg_advisory_xact_lock(hashtext('sc500_enroll:' + siteCode))` kilidiyle `sc500_enrollments`'ı pasife alıp sürüm artıran, `access_cards`'ı iptal eden ve `sync_now` ekleyen ortak bir iptal yardımcısı yazıp tüm yaşam döngüsü akışlarına bağlayın; hesap silmede kişisel alanları anonimleştirin; yönetici `GET/PATCH/POST .../enrollments/:id/revoke` uçlarını ekleyin.

#### S-C3. Kapı bazlı yetki kaldırma (`door_access_overrides`) SC500D `local_control_token`'ı döndürmüyor
- **Dosyalar:** `server/src/services/membership_service.js:2945-2964, 3098-3104`, `server/src/services/local_token_service.js:38-55`
- **Sorun:** `setDoorAccessOverride` ve `setBulkDoorAccessOverride` yalnız `rotateTokensForDevices({ deviceIds: [door.assigned_device_id] })` çağırıyor. SC500D-only kapıda `assigned_device_id` `NULL` olduğu için işlem tamamen boşa düşüyor; hibrit kapıda bile `sc500_bridge_devices.local_control_token_enc` dönmüyor.
- **Üreme Senaryosu:** Sakin kapı anahtarını önbelleğe alır; yönetici o kapı için `door_access_overrides (is_allowed = FALSE)` verir; sakin LAN UDP üzerinden kapıyı açmaya devam eder.
- **Çözüm:** `rotateSc500TokensForDoor({ siteCode, doorId, reason })` (+ `sync_now`) yazıp `setDoorAccessOverride`, `setBulkDoorAccessOverride`, `unassignDoorDevice` ve `deleteDoor` yollarından çağırın.

#### S-C4. `access_cards` oluşturma/iptal işlemleri `sc500_enrollments` sürüm ve köprü senkronizasyonundan kopuk
- **Dosyalar:** `server/src/modules/card_access_service.js:140-181`, `server/src/modules/sc500_access_service.js:273-290`
- **Sorun:** `createAccessCard` ve `revokeAccessCard` yalnız `access_cards` tablosunu değiştiriyor; `sc500_enrollments` oluşturmuyor, `version` artırmıyor ve `sync_now` kuyruğa almıyor.
- **Üreme Senaryosu:** Kart iptal edilince sonraki `credentials/sync` boş `enrollments: []` ve `active: false` kart döndürür; köprü eski `card_no`'yu silmez. Enrollment'ı olmayan kişiye kart eklendiğinde `enrollid: null` kalır ve SC500D'ye hiç gitmez.
- **Çözüm:** `sc500_access` açık sitelerde kart ekleme/iptal işlemlerini `sc500_enroll:<siteCode>` kilidi altında `sc500_enrollments.version` artırımı ve `sync_now` ile bağlayın.

### Yüksek (6)

#### S-H1. Çift ve hayalet `door_access_logs` kayıtları (4 farklı yol)
- **Dosyalar:** `server/src/routes/app_doors_routes.js:244-290, 555-604`, `server/src/services/door_log_service.js:331-389, 419-461`, `server/src/modules/sc500_access_service.js:158-246, 972-1012`
- **Sorun:**
  1. Her SC500D LAN açma (`local-open-notify` + `events/batch`) **2 satır** log düşüyor (`door_log_service.js` `sc500_app_local`/`sc500_nfc_tap_local` eşleştirmiyor).
  2. `local-open-notify` (`trigger_source: "nfc_tap"`) tekrarları tekilleştirilmiyor.
  3. `POST /app/doors/:id/open` idempotent retry'da (`sc500Res.duplicate === true`) yine `auditLog` ve `recordDoorAccessLog` yazıyor.
  4. Uzaktan açma `202` kuyruk anında loglanıyor; cihaz çevrimdışıysa, 10 sn TTL dolarsa veya köprü `failed` dönerse hayalet başarılı giriş kaydı oluşuyor.
- **Çözüm:** `duplicate` ise loglamayın; `door_log_service` tekilleştirme/uzlaştırma kümesine `sc500_app_local` ve `sc500_nfc_tap_local` ekleyin; uzaktan SC500D açma logunu `completeBridgeCommand` (`status === 'done'`) aşamasında yazın/uzlaştırın.

#### S-H2. `POST /app/doors/:id/open` SC500D terminal `online` durumunu kontrol etmiyor; `heartbeatBridge` kopmayı 180 sn gizliyor
- **Dosyalar:** `server/src/modules/sc500_access_service.js:116-148, 800-852, 940-941, 972-975`
- **Sorun:** `dispatchSc500RemoteOpen` yalnız `bridgeOnline` kontrol ediyor; terminal WS bağlantısı kopukken yine `202 Accepted` dönüyor. `heartbeatBridge` ise `d.online === false` bildirimlerini yok saydığı için `online: true` 180 sn daha sürüyor.
- **Çözüm:** Heartbeat `online: false` geldiğinde terminal çevrimiçi durumunu hemen güncelleyin ve `bridgeOnline && !online` ise `409 DEVICE_OFFLINE` döndürün.

#### S-H3. Long-polling lost wake-up yarış koşulu ve PM2 cluster uyumsuzluğu
- **Dosyalar:** `server/src/modules/sc500_access_commands.js:19-28, 116-144`
- **Sorun:** `waitForBridgeCommands` önce `claimPendingCommands` çalıştırıp sonra `wakeEmitter.once` bağlıyor; arada gelen `open_door` (10 sn TTL) uyanma sinyalini kaçırıp 25 sn uyuyabiliyor. Ayrıca süreç-içi `EventEmitter` çoklu PM2 işçisinde işçiler arası uyanmaz.
- **Çözüm:** Dinleyiciyi `claimPendingCommands` **öncesinde** bağlayın (`wokeDuringClaim` bayrağıyla). Çoklu işçi kullanılacaksa PostgreSQL `LISTEN`/`NOTIFY` ekleyin.

#### S-H4. `revokeBridge` bağlı cihazları pasif yapmıyor
- **Dosyalar:** `server/src/modules/sc500_access_service.js:468-503, 745-752`, `server/src/modules/sc500_access_schema.js:70`
- **Sorun:** `sc500_bridge_devices.is_active = TRUE` kaldığı için aynı `local_uid` yeni köprüde `409 LOCAL_UID_EXISTS` hatası veriyor; `upsertBridgeDevice` iptal edilmiş köprüye cihaz bağlanmasına izin veriyor; `getMySc500Credentials` iptal edilmiş köprü kapılarını döndürmeye devam ediyor.
- **Çözüm:** `revokeBridge` transaction'ında bağlı cihazları pasife alın, `upsertBridgeDevice`'ta aktif köprü şartı koyun ve `getMySc500Credentials` sorgusunu aktif `sc500_bridges` ile birleştirin.

#### S-H5. `SC500_SECRET_KEY` yoksa `JWT_SECRET`'a sessiz düşüş
- **Dosyalar:** `server/src/modules/sc500_access_common.js:44-73`, `server/src/modules/sc500_access_service.js:48-55`, `server/src/config/env.js:179-190, 275-305`
- **Sorun:** `JWT_SECRET` değiştirildiğinde (rotasyon) tüm şifreli `totp_secret_enc` ve `local_control_token_enc` çözülemez hâle gelir; `safeDecrypt` hatayı sessizce yutup `null` döndürür ve köprülere boş anahtar/sır gönderilir.
- **Çözüm:** `SC500_SECRET_KEY` eksikse açılış uyarısı basın, `SC500_SECRET_KEY_PREVIOUS` geri dönüşlü çözme ekleyin ve çözme hatasında sessizce `null` basmak yerine oran-sınırlı hata logu üretip senkronu durdurun.

#### S-H6. `GET /app/my-doors` SC500D bilgisi döndürmüyor; `GET /app/doors/:id/status` hibrit kapıda fallback yapmıyor
- **Dosyalar:** `server/src/services/door_service.js:328-430`, `server/src/utils/helpers.js:419-468`, `server/src/routes/app_doors_routes.js:142-178, 230-241`
- **Sorun:** `listAccessibleDoorsForUser` yalnız `devices` tablosunu birleştiriyor; SC500D-only kapılar listede `assigned_device_uid: null`, `assigned_device_is_online: false` görünüyor. `/status` ise `getSc500LocalControlForDoor` yedeğini yalnız `!door.assigned_device_uid` içinde çağırıyor (hibrit kapıda ESP32 çevrimdışıyken SC500D durumunu/anahtarını vermiyor).
- **Çözüm:** `GET /app/my-doors` yanıtına SC500D meta verisini (`hw`, `local_uid`, `online`) ekleyin ve `/status` içinde `deviceStatus.mqtt_connected !== true` durumunda SC500D yedeğini de çalıştırın.

### Orta (5)

- **S-M1. `syncBridgeCredentials` sayfalama & kart yığını & `BIGSERIAL` yarış riski** (`sc500_access_service.js:250-356`, `sc500_access_schema.js:88`): `has_more: length >= limit` off-by-one (tam `limit` satırda gereksiz `true` döner; `LIMIT $3 + 1` kullanılmalı). `access_cards` her 30 sn'de tüm aktif/iptal kartları sayfalama olmadan döndürüyor. Advisory kilit almayan herhangi bir eşzamanlı `version` güncellemesi sırasız commit ile atlanabilir.
- **S-M2. `POST /app/doors/:id/open` `request_id` çakışması** (`app_doors_routes.js:250`, `sc500_access_commands.js:68-87`): Aynı köprüde farklı kapı veya kullanıcı aynı `X-Request-Id` kullanırsa `ON CONFLICT DO NOTHING` ilk komutu döndürüp yeni kapıyı açmaz. `u${userCode}:d${doorId}:${rawRequestId}` ile ad-alanlanmalı.
- **S-M3. `createOrEnsureEnrollment` sessiz hataları & `max_uses`** (`sc500_access_service.js:580-615`, `sc500_access_common.js:212-243`): Bozuk `valid_to` (`"2026-99-99"`) `400` yerine `null` (süresiz) yapılıyor; `valid_to <= valid_from` denetlenmiyor; mevcut kayıtta yeni tarih/`max_uses`/`display_name` sessizce yok sayılıyor; `max_uses` hiçbir katmanda uygulanmıyor.
- **S-M4. `rotateTokensForSite` SC500D hatalarını yutuyor & modül kapatmada anahtar dönmüyor** (`local_token_service.js:61-86`, `account_deletion_service.js:968-990`, `module_service.js:274-276`, `platform_modules_schema.js:168-170`): `throwOnError: true` SC500D hatasında yok sayılıyor; `rotateSc500TokensForSite` `sync_now` eklemiyor; `sc500_access` kapatıldığında SC500D anahtarları dönmüyor.
- **S-M5. `sc500_nfc_public_routes.js` sertleştirme eksikleri** (`sc500_nfc_public_routes.js:34-128`, `security_headers.js:1-22`): `/nfc/door` HTML yanıtında `Content-Security-Policy` ve rate limiter yok; eksik `ANDROID_APP_LINK_SHA256` / `IOS_APP_LINK_APP_ID` açılış uyarısı olmadan boş `200` döndürüyor; yedek `sitekapi://open?...` bağlantısından `u=` (`local_uid`) düşmüş.

### Düşük (2)

- **S-L1. `sc500_bridge_events` ve `sc500_bridge_commands` sınırsız büyüyor** (`maintenance_service.js:16-140`): `door_access_logs` 30 günde temizleniyor ama bu iki tablo temizlenmiyor (30 gün / 7 gün saklama politikası eklenmeli).
- **S-L2. Küçük veri/durum kodu hataları:** `sc500_access_service.js:218-227` (`COALESCE(e.user_code, sp.user_code)` seçilmiyor), `sc500_access_common.js:295` (eksik/sayısal olmayan `access` alanı `0` yerine `1`/onay sayılıyor), `sc500_access_commands.js:147-160` (geçersiz `cmdId` `404 BRIDGE_NOT_FOUND`, olmayan `cmdId` `400 COMMAND_NOT_FOUND` dönüyor).

---

## 2. Python Yerel Köprü (`kapi_qr/sc500_server`)

### Kritik (5)

#### B-C1. `allow_all_qr` varsayılan `'1'` — rastgele her QR kod kapıyı açar
- **Dosyalar:** `storage.py:51`, `qr_auth.py:237-238`, `dashboard.py:372`, `dashboard.py:79-85`
- **Sorun:** İlk DB kurulumunda `allow_all_qr = '1'` yazılıyor. `verify_qr()` içinde `GQ1`/`GUDE`/yerel tabloda eşleşmeyen her QR (ör. herhangi bir web URL'i veya fiş QR'ı) `access: 1` döndürüyor.
- **Çözüm:** Varsayılanı `'0'` yapın; `cfg.remote_enabled == True` iken `allow_all_qr`'ı tamamen yok sayın; açıksa `_security_warnings()` içinde yüksek öncelikli uyarı gösterin.

#### B-C2. Kart iptali (`active: false`) ne SQLite `card_no`'yu ne de SC500D `backupnum: 11`'i temizliyor
- **Dosyalar:** `remote_bridge.py:247-257, 281-294`, `sc500_ws.py:438-475`
- **Sorun:** `pull_credentials_once()` `active !== True` kartları atlıyor; `sync_device_users()` `card_no == ""` olduğunda `deleteuser(enrollid, backupnum=11)` göndermiyor. Çalıntı/iptal kart SC500D hafızasında sonsuza kadar geçerli kalıyor.
- **Çözüm:** Tüm `cards` listesine göre aktif kartı kalmayan yerel kullanıcıların `card_no` alanını `""` yapıp `version` artırın; `sync_device_users()` içinde `card_no == ""` iken `deleteuser(backupnum=11)` (ve `pin == ""` iken `backupnum=10`) gönderin.

#### B-C3. Panel API'si kriptografik sırları sızdırıyor + varsayılan `CORS: *`
- **Dosyalar:** `dashboard.py:57-67, 114-125, 165-169, 265, 268-274, 362-404`, `storage.py:322-332`, `config.py:22-23`, canlı `config.json:6-7`
- **Sorun:** `_serialize_user()` ham `totp_secret`, tam `card_no` ve düz `pin` döndürüyor; `storage.list_devices()` ham `local_control_token` döndürüyor (`/api/state`, `/api/users`, `/api/devices`). `cors_allowed_origins` varsayılan `"*"` ve `local_api_key` boş olduğundan güvenlik PC'deki herhangi bir web sayfası `http://127.0.0.1:8080/api/state` okuyup tüm sırları çalabilir, `POST /api/opendoor` veya `POST /api/bridge/config` ile `api_token`'ı ele geçirebilir.
- **Çözüm:** Yanıtlardan `totp_secret`, `pin`, `local_control_token` alanlarını kaldırın (boolean ve `mask_card` döndürün). Varsayılan CORS'u `"http://127.0.0.1:8080,http://localhost:8080"` yapın, yazma isteklerinde `Content-Type: application/json` zorunlu kılın ve CSRF/API anahtarı koruması ekleyin.

#### B-C4. Yıkıcı ve mutasyon uçları `REMOTE_MANAGED` kilidini atlıyor
- **Dosyalar:** `dashboard.py:442-450, 550-608, 648-693, 703-707, 725-730`
- **Sorun:** `remote_enabled=True` iken yalnız `POST/DELETE /api/users` engelli. `/api/command` (`cleanuser`, `initsys`, `setuserinfo`, `setdevinfo`), `/api/device/maintenance`, `/api/users/clean_inactive`, `GET /api/device/users?import=1`, `/api/device/user/enable`, `DELETE /api/device/user`, `POST/DELETE /api/qrcodes`, `POST /api/settings` (`allow_all_qr`) ve `POST /api/bridge/config` hâlâ açık. Ayrıca `POST /api/opendoor` istemciden gelen `source: "remote_bridge"` değerine güvenip VPS log senkronunu bastırabiliyor (`needs_remote_sync=False`).
- **Çözüm:** Uzak modda bu mutasyon uçlarına `403 REMOTE_MANAGED` döndürün; `/api/command` ve yıkıcı bakım komutlarını sıkı allowlist/bakım bayrağı arkasına alın; `/api/opendoor`'da istemci `source="remote_bridge"` değerini yok sayın.

#### B-C5. DPAPI `CurrentUser` kapsamı NSSM (`LocalSystem`) ve Zamanlanmış Görev (`SYSTEM`) servislerini çökertiyor
- **Dosyalar:** `dpapi_store.py:42-48`, `config.py:88-90, 113-114`, `install_service_nssm.ps1:54-69`, `install_autostart.ps1:25`
- **Sorun:** `protect_secret()` yalnız `CRYPTPROTECT_UI_FORBIDDEN (0x01)` kullanıyor (`CurrentUser`). Kullanıcı oturumunda şifrelenen `api_token`, `SYSTEM`/`LocalSystem` servisi açıldığında `CryptUnprotectData` hatası verip 5 sn'lik çökme döngüsüne giriyor.
- **Çözüm:** Sıkı NTFS ACL (`SYSTEM` + `Administrators`) ile `CRYPTPROTECT_LOCAL_MACHINE (0x04)` kullanın veya servisi özel hesap altında çalıştırıp şifrelemeyi o hesapla yenileyin.

### Yüksek (9)

- **B-H1. UTC ↔ UTC+3 saat dilimi kayması** (`remote_bridge.py:16-28, 213-214, 271-272`, `sc500_ws.py:490-491`, `qr_auth.py:98, 128-131`): VPS UTC `valid_from`/`valid_to` yerel saate çevrilmeden kesildiği için geçiş izinleri **3 saat erken** bitiyor; köprüden VPS'e giden saat dilimsiz loglar VPS'te **+3 saat ileri** yazılıyor.
- **B-H2. Boş `sn` "zehirli kayıt" kuyruk kilitlenmesi** (`dashboard.py:551-555`, `remote_bridge.py:203-237, 381-391`, `sc500_ws.py:218-226`, `storage.py:730-735`): `sn=""` ile oluşan tek bir `synced=0` satırı VPS `400` döndürerek sonraki tüm site olaylarının aktarımını süresiz durduruyor.
- **B-H3. QR-only / pasif kullanıcıda delta & tam senkron tıkanması** (`sc500_ws.py:426-437, 476-505`, `storage.py:442`): Cihazda olmayan kullanıcıda `deleteuser`/`enableuser(0)` `result: false` dönünce `break` nedeniyle `synced_version` ilerlemiyor ve tüm senkron kilitleniyor; `setuserlock` dönüş değeri kontrol edilmiyor.
- **B-H4. `reg` atlayan WebSocket istemcisi `allowed_devices` kontrolünü aşıyor** (`sc500_ws.py:725-862`): `is_device_allowed` yalnız `cmd == "reg"` içinde çalışıyor; sahte LAN istemcisi `reg` göndermeden `sendlog`/`sendqrcode` enjekte edebilir.
- **B-H5. Giden (`TX ->`) WS logları `log_redact.py`'ı atlıyor** (`sc500_ws.py:114-118, 143-146`, `log_redact.py:55-76`): `_send_raw()` `dict` yerine `str` logladığı için tam kart/PIN/fotoğraf düz metin loglanıyor; `ret == "getuserinfo"` yanıtları da maskelenmiyor.
- **B-H6. `GQ1` `max_uses` (tek kullanımlık misafir QR) saklanmıyor ve uygulanmıyor** (`storage.py:67-80, 129-143`, `remote_bridge.py:265-278`, `qr_auth.py:103-146`).
- **B-H7. `pull_credentials_once()` `has_more` sayfalamasını yok sayıyor** (`remote_bridge.py:239-313`): 500+ kayıtlı sitelerde tek sayfada duruyor.
- **B-H8. `reconcile_on_connect` sabit `days_back=1`** (`sc500_ws.py:521-533, 707-708`): PC 2+ gün kapalı kalırsa aradaki günlerin logları çekilmiyor.
- **B-H9. `compute_event_uid()` aynı saniyedeki `open_door`/sistem olaylarını çakıştırıp düşürüyor** (`storage.py:13-22, 678`, `sc500_ws.py:218-227`): `kind`/`source`/`user_code` hash dışında.

### Orta (7)

- **B-M1. `remote_site_code` açılışta `/bridge/v1/claim` ile kaydedilmiyor; boş `cfg.site_code` site doğrulamasını atlıyor** (`remote_bridge.py:194-196`, `qr_auth.py:114-116`, `dashboard.py:92-103, 667-671`).
- **B-M2. `sendlog`/`open_door` tür sınıflandırma ve çift QR logu** (`sc500_ws.py:218-226, 667-697, 808-819`): `mode=13` (QR yankısı) çift log, `mode=2` (PIN) ve `mode=0` (sensör/röle) VPS'te `sc500_card` olarak yazılıyor; `user_code` doldurulmuyor.
- **B-M3. Long-polling `open_door` yerel `request_id` idempotency eksikliği ve kırılgan `source` çift-log kontrolü** (`remote_bridge.py:365-417`, `sc500_ws.py:225`).
- **B-M4. Kurumsal TLS proxy uyumsuzluğu (`Missing Authority Key Identifier`)** (`remote_bridge.py:157-180`): Python 3.13+ Windows `VERIFY_X509_STRICT` nedeniyle Fatih vb. ağlarda tüm HTTPS çağrıları başarısız oluyor; sertifika doğrulamasını kapatmadan `truststore`/CA bundle veya opt-in strict ayarı eklenmeli.
- **B-M5. `LOCALCTRL_V2/V3` çoklu NIC broadcast `/24` varsayımı, v2 üzerinden iptal aşımı, çevrimdışı reklam ve yerel süre kontrolü eksikliği** (`local_ctrl_v2.py:142-163, 345-359, 372-377, 433-446, 488-496`, `config.py:28`).
- **B-M6. Cihaz `use_qrcode != 1` kontrolü ve uyarısı yok** (`sc500_ws.py:699-710, 766-798`). *(Bugünkü canlı testte `use_qrcode=2` sessiz QR arızasına yol açtı.)*
- **B-M7. Eski `offline_qr_secret` placeholder ve legacy QR (`GUDE`/`GUDE30`) replay/silinmiş kullanıcı açıkları** (`config.py:53`, `qr_auth.py:149-221`, `dashboard.py:100-103, 656-664`).

### Düşük (4)

- **B-L1.** `_maybe_int()` sayısal PIN ve tamamen rakamdan oluşan `hex_plain` kart UID'lerinde baştaki sıfırları siliyor (`sc500_ws.py:34-38, 446, 460`).
- **B-L2.** `POST /api/bridge/config` eksik alanlar (`site_code`, `card_uid_format`, `local_ctrl_accept_v2`, uçlar), `_read_json()` boyut sınırı yok ve `local_api_key`/`offline_qr_secret` diskte düz metin (`dashboard.py:165-169, 666-683`, `config.py:69-75`).
- **B-L3.** Kart-only senkron yerel kullanıcı meta verisini sıfırlıyor; aynı `enrollid`'de birden fazla aktif kart sessizce birbirinin üzerine yazıyor (`remote_bridge.py:254, 284-293`).
- **B-L4.** `server.py`'de kullanılmayan `signal` (temiz `SIGTERM` yok), `_post_reg_tasks` iptal takibi yok, periyodik günlük `settime` zamanlayıcısı yok, statik QR içerikleri `/api/events` ve CSV dışa aktarımında açık görünüyor (`server.py:2, 26-39`, `sc500_ws.py:699-710`, `dashboard.py:240-262, 412-425`).

---

## 3. Flutter Mobil & Android/iOS (`site_yonetim/lib`, `android`, `ios`)

### Kritik (5)

#### F-C1. `Sc500QrService.refreshFromServer()` proje genelinde hiç çağrılmıyor
- **Dosyalar:** `lib/services/sc500_qr_service.dart:222-271`, `lib/services/auth_service.dart:135-182, 295-333, 3481, 4251`, `lib/app.dart:398-408`
- **Sorun:** Çevrimdışı `GQ1` QR önbelleği hiçbir zaman doldurulmuyor; internetsiz NFC dokunuşunun 3. katmanı (`Sc500QrView` yedeği) boş önbellek nedeniyle hep başarısız oluyor.
- **Çözüm:** `AuthService` üzerinden giriş, oturum yenileme, `initialize()` ve uygulama öne gelme (`resumed`) anlarında throttled `refreshFromServer()` çağırın.

#### F-C2. `Sc500QrView` ve `NfcDoorTagWriterView` arayüz navigasyonuna bağlanmamış
- **Dosyalar:** `lib/ui/views/sc500_qr_view.dart:9`, `lib/ui/views/nfc_door_tag_writer_view.dart:10`, `lib/app.dart:304`, `lib/ui/widgets/resident_door_remote_card.dart:382`, `lib/ui/widgets/admin_door_status_card.dart:440`
- **Sorun:** `NfcDoorTagWriterView` hiçbir dosyadan import edilmiyor. `Sc500QrView` ise yalnız NFC fallback içinde açılıyor; sakin doğrudan kapı kartından çevrimdışı QR ekranını açamıyor.
- **Çözüm:** `Sc500QrView`'ı kapı aksiyonlarına (`"SC500D QR Göster"`), `NfcDoorTagWriterView`'ı yönetici/süper kapı menülerine bağlayın.

#### F-C3. SC500D-only kapılar (`assigned_device_uid == null`) tüm Flutter ekranlarında "Cihaz atanmamış / KAPALI" diye engelleniyor
- **Dosyalar:** `lib/models/door_runtime_status.dart:93-132`, `lib/ui/widgets/resident_door_remote_card.dart:54-65, 85-140`, `lib/ui/widgets/admin_door_status_card.dart:239-243`, `lib/ui/widgets/individual_door_card.dart:75-90`, `lib/ui/views/individual_home_view.dart:164-176`, `lib/ui/pages/home_page.dart:3885-3895`, `lib/services/auth_service.dart:3589-3600, 4267-4276, 4303-4313`, `lib/services/voice_door_service.dart:426-438`, `lib/ui/views/nfc_door_tag_writer_view.dart:55-62`
- **Sorun:** `DoorRuntimeStatus.fromJson` sunucudan gelen `online` ve `hw` alanlarını okumuyor. Tüm UI ve LAN yardımcıları `door.assignedDeviceUid` bekliyor; `NfcDoorTagWriterView` `u=` parametresini boş üretiyor.
- **Çözüm:** `online` ve `hw` alanlarını ayrıştırın; `hw == 'sc500d' && online` durumunu çevrimiçi sayın ve etkin `local_uid`'yi `door.assignedDeviceUid ?? runtimeStatus?.deviceUid` üzerinden çözün.

#### F-C4. Android `NfcReaderBridge.kt`, `writeNdefUri`/`cancelWrite` sonrası `enableReaderMode`'u kapatmıyor
- **Dosyalar:** `android/app/src/main/kotlin/tr/com/gudeteknoloji/siteyonetim/NfcReaderBridge.kt:177-190, 208-218, 228-244, 246-352`, `MainActivity.kt:233`
- **Sorun:** Etiket yazma ekranı açılıp çıkıldıktan sonra `sessionActive = true` kalıyor; Android pasif `ACTION_NDEF_DISCOVERED` kapı dokunuşlarını uygulama açıkken kalıcı olarak yutuyor.
- **Çözüm:** Okuyucu oturumu ile tek seferlik yazma oturumunu ayırıp `handleWriteTag` `finally` bloğu ve `cancelPendingWrite()` içinde `disableReaderMode()` çağırın.

#### F-C5. `AuthService.logout()` çevrimdışı `Sc500QrService` sırlarını temizlemiyor (hesaplar arası sızıntı)
- **Dosyalar:** `lib/services/auth_service.dart:1074-1113`, `lib/app.dart:152-172`
- **Sorun:** Çıkışta veya hesap değişiminde `sc500_qr_credentials_v1` (`FlutterSecureStorage`) ve `_nfcDoorTapDebouncer` temizlenmiyor; önceki kullanıcının çevrimdışı `GQ1` sırrı cihazda kalıyor.
- **Çözüm:** `logout()` ve kullanıcı değişiminde `await _sc500QrService.clear()` ve `_nfcDoorTapDebouncer.clear()` çağırın.

### Yüksek (4)

- **F-H1. `LocalDoorService.openDoor()` `_withWifiBound()` çağırmıyor ve soğuk başlangıçta aktif UDP keşfi / `access.ip` kullanmıyor** (`local_door_service.dart:164-177, 736-808, 903, 924-1102`, `auth_service.dart:4195-4196`): İnternetsiz site Wi-Fi + mobil veri açıkken Android UDP paketini hücresel ağa yönlendirir.
- **F-H2. `user_revoked` önbellekteki `user_key`'i silmiyor, doğrulanmamış beacon v3→v2 düşürmesine izin veriyor ve `canTryLocalDoorOpen`/`commandEnabled` v3-only veya `ip=null` durumunu reddediyor** (`local_door_service.dart:960-965, 1061-1071`, `auth_service.dart:3589-3600, 4124-4172, 4198-4226`, `door_runtime_status.dart:93-97`).
- **F-H3. iOS Universal Links (`Runner.entitlements`) ve CoreNFC NDEF yazma eksik** (`ios/Runner/Info.plist`, `ios/Runner/AppDelegate.swift:37-71`).
- **F-H4. `NfcReaderBridge.kt` `pendingWrite` yarış koşulu** (`NfcReaderBridge.kt:99-104, 228-244`): `AtomicReference.getAndSet(null)` olmadan eşzamanlı iptal/yazma `IllegalStateException: Reply already submitted` çökmesine yol açabilir.

### Orta (4)

- **F-M1. Pasif NFC dokunuşu `door_control` kapalı kontrolünü atlıyor, geofence (`403 GEOFENCE_LOCATION_REQUIRED`) kapılarda başarısız oluyor, çıkış yapmışken görsel bildirim göstermiyor ve `Sc500QrView`'a `onRefresh` vermiyor** (`app.dart:212-233, 275-312`, `auth_service.dart:4178-4265`).
- **F-M2. `NfcReaderBridge.kt` fabrika boş (`NdefFormatable`) etiketleri reddediyor, başarısız `lockReadOnly` durumunu `ok: true` döndürüyor ve `NfcDoorTagWriterView` `siteName == null` iken `'null — ...'` yazıyor** (`NfcReaderBridge.kt:253-266, 318-335`, `nfc_door_tag_writer_view.dart:200`).
- **F-M3. `Sc500QrCredential` `validFrom`'u yok sayıyor; `Sc500QrView` `validTo` geçse de QR üretmeye devam ediyor ve `FLAG_SECURE` içermiyor** (`sc500_qr_service.dart:59-62, 274-284`, `sc500_qr_view.dart:56-65, 183`).
- **F-M4. `NfcDoorTapDebouncer` başarısız dokunuşlarda da 4 sn bekleme penceresini yakıyor** (`nfc_door_tag_service.dart:166-172`, `app.dart:290-292`).

### Doğrulanan Güvenli Alanlar
- `Sc500QrService` ve `AuthService` yerel önbellekleri `FlutterSecureStorage` kullanıyor; `AndroidManifest.xml:36-38` `allowBackup="false"`.
- `MainActivity` (`launchMode="singleTop"`) ve `app_links 6.4.1` ile `ACTION_NDEF_DISCOVERED` soğuk/sıcak başlangıç uyumlu.
- `triggerSource: 'nfc_tap'` tüm katmanlarda (`LOCALCTRL` v2/v3, `openDoor`, `notifyLocalDoorOpened`) doğru taşınıyor.
- `ANDROID_PACKAGE` (`tr.com.gudeteknoloji.siteyonetim`) `android/app/build.gradle.kts` ile birebir eşleşiyor.

---

## 4. Önerilen 3 Paketlik Düzeltme Planı

1. **Paket 1 — Güvenlik & Yetki İptali (Acil)**
   - Köprü: `allow_all_qr='0'` (uzak modda kapalı), API sır maskeleme + sıkı CORS, `REMOTE_MANAGED` tam kilidi, `reg` öncesi WS engeli, `TX ->` log redaksiyonu, DPAPI servis kapsamı.
   - Sunucu: sakin/kişi/üyelik/hesap silme ve `door_access_overrides` iptallerinin `sc500_enrollments`, `access_cards`, `revoked_users` ve SC500D `deleteuser(backupnum=11)` ile bağlanması; `SC500_SECRET_KEY` uyarısı ve `PREVIOUS` anahtar desteği; `revokeBridge` kaskadı.
   - Flutter: `logout()` sırasında `Sc500QrService.clear()`, `user_revoked` anahtar silme, v3→v2 düşürme kilidi, `NfcReaderBridge.kt` `AtomicReference`.

2. **Paket 2 — Uçtan Uca Çalışma & UI Entegrasyonu**
   - Sunucu: `(door_control OR sc500_access)` modül uyumu, `/app/my-doors` SC500D meta verisi ve hibrit `/status` yedeği.
   - Köprü: UTC ↔ UTC+3 saat dilimi dönüşümü, `remote_site_code` `/bridge/v1/claim` kalıcılığı, `use_qrcode != 1` uyarısı, `local_ip`/çoklu NIC broadcast ve kurumsal TLS proxy seçeneği.
   - Flutter: `Sc500QrService.refreshFromServer()` tetikleyicileri, `Sc500QrView` ve `NfcDoorTagWriterView` navigasyon bağlantıları, SC500D-only kapı UI desteği, `LocalDoorService` `_withWifiBound()` + aktif keşif, `NfcReaderBridge.kt` `disableReaderMode` + `NdefFormatable`, iOS `Runner.entitlements`.

3. **Paket 3 — Dayanıklılık, Log Temizliği ve Sertleştirme**
   - Çift ve hayalet `door_access_logs` giderilmesi, `request_id` ad-alanlama, boş `sn` zehirli kuyruk koruması.
   - Long-polling lost wake-up yarışı (+ PM2 cluster için `LISTEN`/`NOTIFY`), `POST /open` terminal `online` kontrolü ve heartbeat `online: false` güncellemesi.
   - `has_more` sayfalaması (`LIMIT + 1`), `reconcile_logs` dinamik gün penceresi, `compute_event_uid` benzersizliği, `max_uses` uygulanması, `sendlog` tür eşlemesi (`pin`/`card`/`face`/`qr`), `/nfc/door` CSP + rate-limit + `u=` deep link ve `maintenance_service.js` 30 günlük temizlik.
   - Canlı log gözlemleri (`B-M8`, `B-M9`): olay listesi `event_time DESC, id DESC` sıralaması, yerel-only olaylarda **"Yerel"** rozeti (`synced=-1`), saha öncesi cihaz eski test loglarının temizlenmesi ve `F-L1` (`easy_view_home_test.dart:281` `ensureVisible` düzeltmesi).

---

## 5. Canlı Log & Test Gözlemleri (2026-12-31 13:14)

### Köprü Paneli Ekran Görüntüsü Bulguları
- **B-M8. Panel log sıralaması & cihazdaki eski test kayıtları:**
  - `Yeni Logları Çek (getnewlog)` işlemi cihaz hafızasında önceden kalmış `2026-05-18` tarihli 6 eski test kaydını çekti.
  - Panel olay tablosu `event_time DESC` yerine `id DESC` ile sıralandığından `2026-05-18` tarihli eski kayıtlar `2026-12-31` kayıtlarının üstünde görünüyor.
  - **Çözüm:** Panel/API sorgusunu `ORDER BY event_time DESC, id DESC` yapın ve saha devreye almadan önce cihazdaki eski test loglarını temizleyin.
- **B-M9. Yerel sistem olaylarında yanıltıcı yeşil "Senkron" rozeti:**
  - `reg`, `disc`, `user_sync` gibi uzak sunucuya gönderilmeyen (`needs_remote_sync=False`) yerel sistem olayları SQLite'ta `synced=1` olarak saklandığı için "Uzak Sunucu" sütununda **"Yerel"** yerine yeşil **"Senkron"** rozeti gösteriyor.
  - **Çözüm:** Yerel-only olayları ayrı bir durum koduyla (`synced = -1` veya `local_only`) saklayıp arayüzde **"Yerel"** rozetiyle ayırın.
- **Canlı doğrulanan önceki bulgular (`B-M2`, `B-H1`, `B-M4`):**
  - `enrollid=0 mode=door_event event=2` (3 adet) ve `remote_open (local_panel)` (`13:13:57`) kayıtlarının `punch` / `Kuyrukta` olarak beklediği; temiz internete geçildiğinde VPS `door_access_logs` tablosuna **`sc500_card` ("SC500D Kullanıcısı")** olarak yanlış sınıflanma (`B-M2`) ve saat dilimsiz ISO nedeniyle **`+3 saat` kayma** (`B-H1`) riski taşıdığı canlı kanıtlandı.
  - `Ethernet 2` (`fatih 5`) SSL proxy engeli nedeniyle toplam 8 olayın `Kuyrukta` biriktiği canlı doğrulandı (`B-M4`).

### Flutter Test Gözlemi
- **F-L1. `test/screens/easy_view_home_test.dart:281` viewport/scroll hatası:**
  - `AuthService.openDoor` imza uyumu `openDoorWithSource` delegasyonu ile 10 mevcut test dosyasına dokunulmadan düzeltildi (`flutter analyze`: **0 hata**).
  - Bağımsız olarak `easy_view_home_test.dart:281` (`AÇIK: hesap / ayar öğeleri ve Yardım da büyük düğme`) testinde `panel_kolay_yardim` düğmesi `Offset(200.0, 2017.5)` konumunda olduğu için `Size(400.0, 1800.0)` test ekranının dışına taşıyor; `t.tap` öncesi `ensureVisible` eklenmesi gerekiyor.
