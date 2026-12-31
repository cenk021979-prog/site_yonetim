# SC500D Geçiş Terminali Erişim Modülü (F1–F7) — Sunucu Sözleşmesi

Bu belge `sc500_access` modülünün sunucu veri modelini, API uçlarını, yetki/hata sözleşmesini ve güvenlik ilkelerini tanımlar (`docs/PLATFORM_GECIS_GENISLEME.md` biçimiyle uyumludur).

## 1. Katalog Girişi
| Kod | Ad | Durum | Varsayılan |
|---|---|---|---|
| `sc500_access` | Gelişmiş Geçiş Terminali (SC500D) | `available` | KAPALI (katalogdaki 23. modül; yalnız süper kullanıcı açar) |

- Modül platform genelinde kapalıyken tüm yeni servis yardımcıları DB sorgusu yapmadan `null` / `0` / `[]` döner; mevcut SmartKeyPass, GM60 ve kartlı geçiş akışlarına sıfır etki eder.

## 2. Veri Modeli (Migration `139_sc500_access.sql` + `ensureSc500AccessSchema`)
Mevcut tablolarda `ALTER` / `DROP` / tip değişikliği yapılmaz; 5 yeni ekleyici tablo kullanılır:
- `sc500_bridges`: `id`, `site_code`, `bridge_uid`, `name`, `key_hash` (SHA-256), `key_last4`, `is_active`, `revoked_at`, `claimed_at`, `last_seen_at`, `app_version`, `last_status JSONB`.
- `sc500_bridge_devices`: `id`, `site_code`, `bridge_id`, `device_sn`, `door_id` (`BIGINT` → `site_doors.id`), `local_uid` (sanal `LOCALCTRL` UID, `^[0-9A-Z_-]{4,32}$`), `local_control_token_enc` (AES-256-GCM), `local_ip`, `is_active`, `last_seen_at`. Tekil: `(bridge_id, device_sn)`.
- `sc500_enrollments`: `id`, `site_code`, `person_id` (`BIGINT` → `site_people.id`), `user_code` (`INTEGER`), `enrollid` (site içi artan, sunucu atar), `kind` (`resident` | `guest`), `display_name`, `totp_secret_enc` (AES-256-GCM), `valid_from`, `valid_to`, `max_uses`, `is_active`, `revoked_at`, `version BIGSERIAL`.
- `sc500_bridge_events`: `id`, `site_code`, `bridge_id`, `event_uid`, `device_sn`, `door_id`, `kind`, `event_time`, `pc_received_at`, `enrollid`, `user_code`, `access`, `source`, `detail JSONB`. **Tekil:** `(bridge_id, event_uid)` (idempotent).
- `sc500_bridge_commands`: `id`, `site_code`, `bridge_id`, `request_id`, `action` (`open_door` | `sync_now` | `ping`), `device_sn`, `payload JSONB`, `status` (`pending` | `running` | `done` | `failed` | `expired`), `result JSONB`, `created_at`, `picked_at`, `completed_at`, `expires_at`, `requested_by`. **Tekil:** `(bridge_id, request_id)`.

- **Kart tek kaynak:** Fiziksel kart UID'leri mevcut `access_cards` tablosundan okunur; `sc500_enrollments` yalnız `enrollid` ve şifreli `totp_secret_enc` tutar.
- **Şifreleme:** `SC500_SECRET_KEY || JWT_SECRET` üzerinden türetilmiş anahtarla AES-256-GCM (`v1:<iv>:<tag>:<ct>`).

## 3. Uç Noktalar

### 3.1 Köprü Uçları (`/bridge/v1/*`)
Kimlik: `Authorization: Bearer <id>.<48-hex>` veya `X-Bridge-Key`. Yanıtlarda `Cache-Control: no-store`.

| Uç | Görev |
|---|---|
| `POST /bridge/v1/claim` | Anahtar doğrulama, site kodu ve senkron aralıklarını döner |
| `POST /bridge/v1/heartbeat` | PC/SC500D çevrimiçi durumu, bekleyen log, disk ve `clock_skew_sec` |
| `POST /bridge/v1/events/batch` | En fazla 200 olay, idempotent (`{ accepted, duplicates }`); `door_access_logs` yansıtma |
| `GET /bridge/v1/credentials/sync?since=&limit=` | Delta `enrollments`, tek kaynak `cards`, şifresi çözülmüş `devices`, `revoked_users` |
| `GET /bridge/v1/commands/wait?timeout=25` | HTTPS Long-Polling (`EventEmitter` + `FOR UPDATE SKIP LOCKED`, Nginx değişikliği gerekmez) |
| `POST /bridge/v1/commands/:id/result` | Komut sonucu bildirimi (idempotent) |

### 3.2 Yönetici Uçları (`/manager/sites/:siteCode/sc500/*`)
Yetki sırası: biçim (`400`) → yetki (`403`) → site (`404`) → modül (`403 MODULE_DISABLED`). Kurul salt okur.

| Uç | Görev |
|---|---|
| `GET /manager/sites/:siteCode/sc500/bridges` | Köprüler ve bağlı cihaz eşlemeleri |
| `POST /manager/sites/:siteCode/sc500/bridges` | Köprü oluşturur (`bridge_key` yalnız bir kez döner) |
| `POST /manager/sites/:siteCode/sc500/bridges/:id/revoke` | Köprüyü iptal eder |
| `PUT /manager/sites/:siteCode/sc500/bridges/:id/devices` | SC500D SN ↔ `door_id` ↔ `local_uid` eşler ve yerel token üretir/döndürür |
| `POST /manager/sites/:siteCode/sc500/enrollments` | Sunucu tarafından `enrollid` ve şifreli `totp_secret` atar/döndürür |

### 3.3 Sakin Ucu
- `GET /app/sc500/credentials` (`Cache-Control: no-store`): kullanıcının yetkili olduğu SC500D kapıları için `{ site_code, site_name, enrollid, kind, secret, step: 30, format: 'GQ1', valid_from, valid_to, doors[] }`.

### 3.4 Halka Açık Pasif NFC Uçları (F4c)
- `GET /.well-known/assetlinks.json` (`ANDROID_APP_LINK_SHA256`)
- `GET /.well-known/apple-app-site-association` (`IOS_APP_LINK_APP_ID`)
- `GET /nfc/door?s=<site_code>&d=<door_id>&u=<local_uid>` (XSS kaçışlı bilgilendirme ve yönlendirme sayfası)

### 3.5 Mevcut Kapı Uçlarına Geriye Uyumlu Eklemeler (F4 / F4b / F4c / F5)
- `GET /app/doors/:id/status`: yalnızca `!door.assigned_device_uid` dalında aktif SC500D varsa `local_control` (`token`, `ip`, `port`, `available` + opsiyonel `proto: 3`, `user_code`, `user_key`) döner.
- `POST /app/doors/:id/open`: SmartKeyPass çevrimiçiyse yalnız MQTT (çift pulse yok); değilse ve SC500D varsa yalnız Long-Polling (`ttlSec: 10`, `source: 'remote_bridge'`); köprü çevrimdışıyken `503 BRIDGE_OFFLINE`. Opsiyonel `trigger_source: "nfc_tap"` → `sc500_nfc_tap_remote`.
- `POST /app/doors/:id/local-open-notify`: opsiyonel `trigger_source: "nfc_tap"` → `sc500_nfc_tap_local`.
- `rotateTokensForSite`: SC500D için güvenli `try/catch` kancasıyla `rotateSc500TokensForSite` çağrılır.

## 4. Geçiş Tetikleyici Türleri (`door_access_logs.trigger_type`)
`sc500_card`, `sc500_qr`, `sc500_pin`, `sc500_app_local`, `sc500_remote`, `sc500_nfc_tap_local`, `sc500_nfc_tap_remote`.

## 5. Hata Kodları
- `400`: `INVALID_BODY`, `COMMAND_NOT_FOUND`
- `401`: `INVALID_BRIDGE_KEY`, `ACCOUNT_DELETED`
- `403`: `MODULE_DISABLED`, `FORBIDDEN_ROLE`, `FORBIDDEN_SITE`
- `404`: `BRIDGE_NOT_FOUND`, `DOOR_NOT_FOUND`, `PERSON_NOT_FOUND`
- `409`: `BRIDGE_EXISTS`, `LOCAL_UID_EXISTS`, `COMMAND_EXPIRED`
- `413`: `BODY_TOO_LARGE`
- `503`: `BRIDGE_OFFLINE`

## 6. Gizlilik ve Güvenlik
- `token`, `api_token`, `totp_secret`, `user_key`, `sig`, `ch`, `PIN` ve tam kart UID hiçbir sunucu veya köprü loguna yazılmaz.
- Deneme erişim (`trial_access_common.js`) oturumlarında `sc500` rota ailesi kapalıdır.

## 7. Saha Öncesi Açık Konular
- Test sitesi kodu (modül açılışı kullanıcı onayıyla yapılır).
- 2–3 gerçek kart ile `card_uid_format` (HEX ↔ SC500D `card_no`) doğrulaması.
- Mağaza yayını öncesi VPS `.env` içine `ANDROID_APP_LINK_SHA256` ve `IOS_APP_LINK_APP_ID` tanımlanması.
- SmartKeyPass ESP32 firmware'ine `LOCALCTRL_V3` eklenmesi (ayrı, sonraki iş; şartname: `kapi_qr/LOCALCTRL_V3.md`).
