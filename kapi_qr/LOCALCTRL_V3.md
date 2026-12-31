# LOCALCTRL_V3 Protokol Şartnamesi

`LOCALCTRL_V3`, mevcut `LOCALCTRL_V2` (UDP `8765`) protokolünün geriye dönük uyumlu bir genişlemesidir. İnternetsiz, site Wi-Fi ağı üzerinden mobil uygulamayla yapılan kapı açma işlemlerinde:

1. Açan kullanıcının `user_code` kimliği kriptografik olarak imzalanır ve kapı geçmişine kişi adıyla yazılır.
2. Her kullanıcıya kapının ana anahtarından (`door_token`) türetilmiş ayrı bir `user_key` verilir.
3. Tek bir kullanıcının yerel erişimi, kapı anahtarını döndürmeden `revoked_users` listesi üzerinden iptal edilebilir.

> **Geriye uyum:** `LOCALCTRL_V2` paketleri, imzaları ve mevcut SmartKeyPass firmware'i (`cihaz_kontrol/`) bu şartnameden etkilenmez.

## 1. Anahtar Türetme

- `door_token`: kapının sunucuda ve köprüde saklanan gizli anahtarı (uygulamaya v3 modunda verilmez; yalnız eski v2 istemcileri için geriye uyum amacıyla tutulur).
- `user_code`: pozitif ondalık tam sayı (`^[1-9][0-9]{0,11}$`).
- `user_key`:

```text
user_key = lowerhex(HMAC-SHA256(key = UTF-8(door_token), msg = UTF-8("LCv3-user|" + user_code)))
```

Çıktı 64 küçük hex karakterdir (32 bayt). Sunucu `user_key`'i hesaplayıp yalnız ilgili kullanıcıya gönderir. Köprü `door_token`'ı bildiği için aynı `user_key`'i anlık türetir; kullanıcı başına anahtar saklamaz.

## 2. İmza Biçimi

- `action`: `"open"` veya `"pulse"`.
- `UID_UPPER`: cihazın (veya SC500D sanal UID'sinin) büyük harfli kimliği.
- `ch`: 16 küçük hex karakter (8 rastgele bayt, v2 ile aynı döndürme kuralları: 10 sn dönüş, 20 sn zaman aşımı, başarılı açmada yenileme).

```text
msg = action + "3|" + UID_UPPER + "|" + ch + "|" + user_code
sig = lowerhex(HMAC-SHA256(key = UTF-8(user_key), msg = UTF-8(msg)))
```

İmza doğrulaması daima sabit zamanlı (`hmac.compare_digest` / eşdeğeri) yapılır.

## 3. UDP Paket Biçimi (Port `8765`)

### İstek (`open` / `pulse`)

```json
{
  "action": "open",
  "v": 3,
  "target_uid": "SC500D_R11033",
  "device_uid": "SC500D_R11033",
  "ch": "0123456789abcdef",
  "u": "1042",
  "sig": "<64-lower-hex>",
  "nonce": "<caller-nonce>"
}
```

### Beacon ve `discover` Alanı

Köprü `beacon` ve `discover` yanıtlarına `proto` dizisini ekler:

- `local_ctrl_accept_v2: true` (varsayılan) → `"proto": [2, 3]`
- `local_ctrl_accept_v2: false` → `"proto": [3]`

Uygulama `proto` içinde `3` değerini görmezse veya `user_key` önbellekte yoksa otomatik olarak `v2` paketini kullanır.

### Hata Kodları

| `error` | Anlam |
|---|---|
| `challenge` | `ch` eksik/eski/geçersiz; yanıtta güncel `ch` döner |
| `unauthorized` | Token yok, KAT başarısız, `v` geçersiz, `u` biçimi bozuk, imza yanlış veya `v2` kapalı |
| `user_revoked` | Kullanıcı (`u`) `revoked_users` listesinde (yeniden deneme yapılmaz) |
| `role_mesgul` | Röle meşgul veya cihaz çevrimdışı (`ch` tüketilmez) |

## 4. Doğrulama Sırası (v3)

1. `token` mevcut ve KAT (`v2` + `v3`) öz-testi başarılı mı? Değilse `unauthorized` (`local_control_available: false`).
2. `u` alanı `^[1-9][0-9]{0,11}$` biçiminde mi? Değilse `unauthorized`.
3. `int(u)` köprünün `revoked_users` listesinde mi? Evetse `user_revoked`.
4. Aynı `(action, v=3, u, ch, sig)` son 3 sn içinde kabul edildi mi? Evetse `{"ok": true, "duplicate": true}` (röle tetiklenmez).
5. `ch` geçerli mi (güncel veya önceki)? Değilse `challenge` + güncel `ch`.
6. `user_key = HMAC-SHA256(door_token, "LCv3-user|" + u)` ile imza sabit zamanlı doğrulanır. Değilse `unauthorized`.
7. Röle meşgul kontrolü; meşgulse `role_mesgul` (`ch` tüketilmez).
8. Röle tetiklenir; olay `source = "sc500_app_local"` ve `user_code = int(u)` ile kaydedilir; `ch` yenilenir ve son-kabul kaydı güncellenir.

## 5. Geçiş Politikası

Köprü `config.json` içinde `local_ctrl_accept_v2` varsayılan olarak `true` gelir. Tüm sakinler v3 destekli uygulamaya geçtikten sonra `false` yapıldığında yalnız v3 istekleri kabul edilir ve anonim yerel açma kalmaz.

## 6. Gizlilik Kuralları

`door_token`, `user_key`, `sig` ve `ch` hiçbir loga yazılmaz.

## 7. Ortak Test Vektörleri

Node, Python ve Dart testleri aynı vektör dosyasını doğrular: `kapi_qr/test_vectors/localctrl_v3.json`.

## 8. Gelecek: ESP32 Firmware Uyarlama Notları

Bu fazda `cihaz_kontrol/` değiştirilmez. İleride SmartKeyPass ESP32 firmware'ine v3 eklendiğinde:

- `yerel_kontrol_cekirdek.h` içine aynı `LCv3-user|` anahtar türetme ve `open3|` imza yolu `mbedtls_md_hmac` ile eklenir (ek RAM gereksinimi yalnız tek bir 32 baytlık geçici buffer).
- `revoked_users` listesi küçük bir halka/sabit dizi veya bloom filtresi olarak MQTT ile iletilebilir.
- Açılış öz-testi `localctrl_v3.json` içindeki `kat_open_1042` ve `kat_pulse_1042` vektörlerini doğrulamalıdır.
