import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

/// SC500D TOTP QR ile erişilebilen tek bir kapı referansı.
@immutable
class Sc500DoorRef {
  const Sc500DoorRef({
    required this.doorId,
    required this.doorName,
    this.localUid = '',
  });

  final int doorId;
  final String doorName;
  final String localUid;

  factory Sc500DoorRef.fromJson(Map<String, dynamic> json) => Sc500DoorRef(
        doorId: (json['door_id'] as num).toInt(),
        doorName: (json['door_name'] ?? '').toString(),
        localUid: (json['local_uid'] ?? '').toString(),
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
        'door_id': doorId,
        'door_name': doorName,
        'local_uid': localUid,
      };
}

/// Sunucunun `GET /app/sc500/credentials` ucundan dönen kişiye özel TOTP QR kimliği.
@immutable
class Sc500QrCredential {
  const Sc500QrCredential({
    required this.siteCode,
    required this.siteName,
    required this.enrollid,
    required this.kind,
    required this.secret,
    required this.doors,
    this.step = 30,
    this.format = 'GQ1',
    this.validFrom,
    this.validTo,
  });

  final int siteCode;
  final String siteName;
  final int enrollid;
  final String kind;
  final String secret;
  final int step;
  final String format;
  final DateTime? validFrom;
  final DateTime? validTo;
  final List<Sc500DoorRef> doors;

  bool isNotYetValidAt(DateTime now) {
    final start = validFrom;
    return start != null && now.isBefore(start);
  }

  bool isExpiredAt(DateTime now) {
    final end = validTo;
    return end != null && now.isAfter(end);
  }

  bool isValidAt(DateTime now) => !isNotYetValidAt(now) && !isExpiredAt(now);

  factory Sc500QrCredential.fromJson(Map<String, dynamic> json) {
    final rawDoors = json['doors'];
    final doors = rawDoors is List
        ? rawDoors
            .whereType<Map>()
            .map((e) => Sc500DoorRef.fromJson(Map<String, dynamic>.from(e)))
            .toList(growable: false)
        : const <Sc500DoorRef>[];
    return Sc500QrCredential(
      siteCode: (json['site_code'] as num).toInt(),
      siteName: (json['site_name'] ?? '').toString(),
      enrollid: (json['enrollid'] as num).toInt(),
      kind: (json['kind'] ?? 'resident').toString(),
      secret: (json['secret'] ?? '').toString(),
      step: (json['step'] as num?)?.toInt() ?? 30,
      format: (json['format'] ?? 'GQ1').toString(),
      validFrom: _parseDate(json['valid_from']),
      validTo: _parseDate(json['valid_to']),
      doors: doors,
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'site_code': siteCode,
        'site_name': siteName,
        'enrollid': enrollid,
        'kind': kind,
        'secret': secret,
        'step': step,
        'format': format,
        'valid_from': validFrom?.toUtc().toIso8601String(),
        'valid_to': validTo?.toUtc().toIso8601String(),
        'doors': doors.map((d) => d.toJson()).toList(growable: false),
      };

  static DateTime? _parseDate(Object? value) {
    if (value == null) return null;
    final text = value.toString().trim();
    if (text.isEmpty) return null;
    return DateTime.tryParse(text);
  }
}

/// Üretilen GQ1 TOTP QR metni ve kalan geçerlilik süresi.
@immutable
class Sc500GeneratedQr {
  const Sc500GeneratedQr({
    required this.qr,
    required this.siteCode,
    required this.enrollid,
    required this.step,
    required this.periodSeconds,
    required this.remainingSeconds,
  });

  final String qr;
  final int siteCode;
  final int enrollid;
  final int step;
  final int periodSeconds;
  final int remainingSeconds;
}

/// Kişiye özel 30 sn'lik çevrimdışı GQ1 TOTP QR üretir:
/// `GQ1|<siteCode>|<enrollid>|<step>|<hmac16>`
/// Node (`sc500_access_common.js`) ve Python (`qr_auth.py`) ile bit-bit aynıdır.
Sc500GeneratedQr generateGq1Qr({
  required String secret,
  required int siteCode,
  required int enrollid,
  int? step,
  int periodSeconds = 30,
  DateTime? now,
}) {
  if (secret.isEmpty) {
    throw ArgumentError.value(secret, 'secret', 'GQ1 QR için secret boş olamaz.');
  }
  final period = periodSeconds < 1 ? 30 : periodSeconds;
  final unixSec = (now ?? DateTime.now()).millisecondsSinceEpoch ~/ 1000;
  final resolvedStep = step ?? (unixSec ~/ period);
  final payload = 'GQ1|$siteCode|$enrollid|$resolvedStep';
  final digest = Hmac(sha256, utf8.encode(secret))
      .convert(utf8.encode(payload))
      .toString()
      .toLowerCase();
  final sig16 = digest.substring(0, 16);
  final remaining = period - (unixSec % period);
  return Sc500GeneratedQr(
    qr: '$payload|$sig16',
    siteCode: siteCode,
    enrollid: enrollid,
    step: resolvedStep,
    periodSeconds: period,
    remainingSeconds: remaining,
  );
}

/// Güvenli depolama soyutlaması (birim testlerde bellek içi sahte depo takılır).
abstract class Sc500SecureStorage {
  Future<String?> read({required String key});
  Future<void> write({required String key, required String value});
  Future<void> delete({required String key});
}

class FlutterSc500SecureStorage implements Sc500SecureStorage {
  const FlutterSc500SecureStorage([
    this._storage = const FlutterSecureStorage(),
  ]);

  final FlutterSecureStorage _storage;

  @override
  Future<String?> read({required String key}) => _storage.read(key: key);

  @override
  Future<void> write({required String key, required String value}) =>
      _storage.write(key: key, value: value);

  @override
  Future<void> delete({required String key}) => _storage.delete(key: key);
}

/// SC500D kişiye özel TOTP QR anahtarlarını sunucudan çeker, güvenli depoda saklar
/// ve internet yokken önbellekten döndürür. Sırlar hiçbir loga yazılmaz.
class Sc500QrService {
  Sc500QrService({
    Sc500SecureStorage? storage,
    DateTime Function()? now,
  })  : _storage = storage ?? const FlutterSc500SecureStorage(),
        _now = now ?? DateTime.now;

  static const String storageKey = 'sc500_qr_credentials_v1';

  final Sc500SecureStorage _storage;
  final DateTime Function() _now;

  /// Güvenli depoda saklanan SC500D QR kimliklerini okur.
  Future<List<Sc500QrCredential>> loadCachedCredentials() async {
    try {
      final raw = await _storage.read(key: storageKey);
      if (raw == null || raw.isEmpty) return const <Sc500QrCredential>[];
      final decoded = jsonDecode(raw);
      if (decoded is! List) return const <Sc500QrCredential>[];
      return decoded
          .whereType<Map>()
          .map((e) => Sc500QrCredential.fromJson(Map<String, dynamic>.from(e)))
          .where((c) => c.secret.isNotEmpty)
          .toList(growable: false);
    } catch (_) {
      return const <Sc500QrCredential>[];
    }
  }

  /// Sunucudan (`GET /app/sc500/credentials`) güncel anahtarları çeker.
  /// - Sunucu boş liste dönerse (yetki/modül iptal) yerel önbelleği siler.
  /// - Ağ hatası olursa yerel önbelleği koruyup mevcut kayıtları döndürür.
  Future<List<Sc500QrCredential>> refreshFromServer({
    required Uri baseUri,
    required String accessToken,
    http.Client? client,
    bool Function()? isStillCurrent,
  }) async {
    final owned = client == null ? http.Client() : null;
    final httpClient = client ?? owned!;
    try {
      final uri = baseUri.resolve('/app/sc500/credentials');
      final response = await httpClient
          .get(
            uri,
            headers: <String, String>{
              'Authorization': 'Bearer $accessToken',
              'Accept': 'application/json',
            },
          )
          .timeout(const Duration(seconds: 10));

      if (isStillCurrent != null && !isStillCurrent()) {
        return const <Sc500QrCredential>[];
      }

      if (response.statusCode == 200) {
        final decoded = jsonDecode(utf8.decode(response.bodyBytes));
        final rawItems = decoded is Map ? decoded['items'] : null;
        final items = rawItems is List
            ? rawItems
                .whereType<Map>()
                .map((e) => Sc500QrCredential.fromJson(Map<String, dynamic>.from(e)))
                .where((c) => c.secret.isNotEmpty)
                .toList(growable: false)
            : const <Sc500QrCredential>[];
        if (items.isEmpty) {
          await clear();
        } else {
          await _storage.write(
            key: storageKey,
            value: jsonEncode(items.map((c) => c.toJson()).toList(growable: false)),
          );
        }
        return items;
      }

      // 401/403 durumunda iptal/oturum düşmüş olabilir: önbelleği temizle.
      if (response.statusCode == 401 || response.statusCode == 403) {
        await clear();
        return const <Sc500QrCredential>[];
      }
      return await loadCachedCredentials();
    } catch (_) {
      if (isStillCurrent != null && !isStillCurrent()) {
        return const <Sc500QrCredential>[];
      }
      // Çevrimdışı: güvenli depodaki son geçerli anahtarlarla devam et.
      return await loadCachedCredentials();
    } finally {
      owned?.close();
    }
  }

  /// Verilen kapı için geçerli (süresi dolmamış) SC500D QR kimliğini döner.
  Future<Sc500QrCredential?> credentialForDoor(int doorId) async {
    final current = _now();
    final items = await loadCachedCredentials();
    for (final cred in items) {
      if (cred.isExpiredAt(current)) continue;
      if (cred.doors.any((d) => d.doorId == doorId)) {
        return cred;
      }
    }
    return null;
  }

  /// Güvenli depodaki tüm SC500D QR kimliklerini temizler.
  Future<void> clear() async {
    try {
      await _storage.delete(key: storageKey);
    } catch (_) {
      // Depo silme hatası yok sayılır.
    }
  }
}
