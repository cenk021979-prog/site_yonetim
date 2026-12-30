# Flutter Entegrasyon Rehberi (Mobile · Web · Windows Desktop)

Bu klasördeki Dart modülleri (`models.dart`, `gude_offline_qr.dart`, `gude_sc500_client.dart`), SC500D Yerel Sunucusuna doğrudan veya `api.gudeteknoloji.com.tr` üzerinden entegre olmak için hazırlanmıştır.

## 1. Sunucu Tarafında Flutter İçin Yapılan Düzenlemeler
* **Tam CORS & Preflight (`OPTIONS`) Desteği:** Flutter Web istekleri bloklanmadan çalışır.
* **Standart REST + `PUT` / `PATCH` & JSON Hata Zarfı:** `/api/*` altında asla HTML hata sayfası dönülmez; tüm boolean alanlar (`online`, `enabled`, `qr_enabled`, `synced`, `has_photo`, `has_card`, `has_pin`) sıkı JSON `bool` (`true`/`false`) olarak döner (Dart `fromJson` tip hatası önlenir).
* **Opsiyonel API Anahtarı (`local_api_key`):** `config.json` içine `local_api_key` tanımlanırsa `/api/*` çağrıları `Authorization: Bearer <key>`, `X-Api-Key: <key>` veya `?api_key=<key>` ile korunur.
* **Native PNG QR Uç Noktası (`/api/qr/png?text=...`):** `flutter_svg` gerektirmeden doğrudan `Image.network()` ile gösterilebilir.
* **Gerçek Zamanlı Olay Akışı (SSE — `GET /api/stream`):** Kart/QR/kapı olayları polling gerektirmeden anında Flutter uygulamasına akar.

## 2. `pubspec.yaml` Bağımlılıkları
```yaml
dependencies:
  http: ^1.2.0
  crypto: ^3.0.3
  qr_flutter: ^4.1.0
```

## 3. Android & iOS Yerel Ağ (HTTP) İzni
Güvenlik odasındaki Yerel Sunucuya LAN üzerinden (`http://192.168.1.103:8080`) bağlanacak Flutter uygulamaları için:
* **Android (`android/app/src/main/AndroidManifest.xml`):**
  ```xml
  <application android:usesCleartextTraffic="true" ...>
  ```
* **iOS (`ios/Runner/Info.plist`):** `NSAllowsLocalNetworking = true` ekleyin.
*(Uzak sunucu `https://api.gudeteknoloji.com.tr` HTTPS olduğu için ek izin gerekmez.)*

## 4. Hızlı Kullanım Örneği (Dart)

```dart
// 1) İstemci oluşturma
final client = GudeSC500Client(
  baseUrl: 'http://192.168.1.103:8080',
  apiKey: null, // config.json -> local_api_key tanımlıysa buraya verin
);

// 2) Kapıyı açma
await client.openDoor(sn: 'SC500D R11033', doorNum: 1, source: 'flutter_mobile');

// 3) İnternetsiz 30 saniyede bir değişen QR (otoparkta internet yokken bile çalışır!)
final totp = GudeOfflineQr.generateTotp30(
  enrollid: 1,
  secret: 'CONFIG_JSON_ILE_AYNI_OFFLINE_QR_SECRET',
  prefix: 'GUDE',
);
// Flutter widget içinde: QrImageView(data: totp.qr, size: 220)

// 4) Canlı geçiş akışını dinleme (Güvenlik tableti / Windows Flutter uygulaması)
client.subscribeEvents().listen((event) {
  print('${event.eventTime} [${event.kind}] ${event.detail}');
});
```
