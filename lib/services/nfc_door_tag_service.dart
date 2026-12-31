import 'package:site_kapi_kontrol/services/sc500_qr_service.dart';

/// Pasif NFC kapı etiketi (`NTAG213` / `NTAG215`) NDEF URI veri sözleşmesi (F4c / K9).
/// Sıfır sır içerir: yalnız `site_code`, `door_id` ve opsiyonel `local_uid`.
class NfcDoorTagPayload {
  const NfcDoorTagPayload({
    required this.siteCode,
    required this.doorId,
    this.localUid,
  });

  static const String canonicalScheme = 'https';
  static const String canonicalHost = 'api.gudeteknoloji.com.tr';
  static const String canonicalPath = '/nfc/door';
  static const String androidPackageName = 'tr.com.gudeteknoloji.siteyonetim';
  static const String triggerSource = 'nfc_tap';

  static final RegExp _positiveIntPattern = RegExp(r'^[1-9][0-9]{0,11}$');
  static final RegExp _localUidPattern = RegExp(r'^[0-9A-Z_-]{4,32}$');

  final int siteCode;
  final int doorId;
  final String? localUid;

  Uri buildUri() {
    final params = <String, String>{
      's': '$siteCode',
      'd': '$doorId',
    };
    final uid = localUid?.trim().toUpperCase();
    if (uid != null && _localUidPattern.hasMatch(uid)) {
      params['u'] = uid;
    }
    return Uri(
      scheme: canonicalScheme,
      host: canonicalHost,
      path: canonicalPath,
      queryParameters: params,
    );
  }

  static NfcDoorTagPayload? tryParseUri(Uri uri) {
    if (uri.scheme.toLowerCase() != canonicalScheme) {
      return null;
    }
    if (uri.host.toLowerCase() != canonicalHost) {
      return null;
    }
    if (uri.path != canonicalPath) {
      return null;
    }
    if (uri.toString().length > 512) {
      return null;
    }

    final rawSite = uri.queryParameters['s']?.trim() ?? '';
    final rawDoor = uri.queryParameters['d']?.trim() ?? '';
    if (!_positiveIntPattern.hasMatch(rawSite) ||
        !_positiveIntPattern.hasMatch(rawDoor)) {
      return null;
    }
    final siteCode = int.tryParse(rawSite);
    final doorId = int.tryParse(rawDoor);
    if (siteCode == null || doorId == null || siteCode <= 0 || doorId <= 0) {
      return null;
    }

    String? localUid;
    if (uri.queryParameters.containsKey('u')) {
      final rawUid = uri.queryParameters['u']?.trim().toUpperCase() ?? '';
      if (rawUid.isNotEmpty) {
        if (!_localUidPattern.hasMatch(rawUid)) {
          return null;
        }
        localUid = rawUid;
      }
    }

    return NfcDoorTagPayload(
      siteCode: siteCode,
      doorId: doorId,
      localUid: localUid,
    );
  }
}

/// Yanlışlıkla çift dokunuş / ardışık NFC okumasını engeller (varsayılan 4 sn).
class NfcDoorTapDebouncer {
  NfcDoorTapDebouncer({this.window = const Duration(seconds: 4)});

  final Duration window;
  final Map<String, DateTime> _lastByKey = <String, DateTime>{};

  bool shouldAllow(NfcDoorTagPayload tag, {DateTime? now}) {
    final at = now ?? DateTime.now();
    final key = '${tag.siteCode}:${tag.doorId}';
    final prev = _lastByKey[key];
    if (prev != null) {
      final diff = at.difference(prev);
      if (!diff.isNegative && diff < window) {
        return false;
      }
    }
    _lastByKey[key] = at;
    return true;
  }

  void reset(NfcDoorTagPayload tag) {
    _lastByKey.remove('${tag.siteCode}:${tag.doorId}');
  }

  void clear() => _lastByKey.clear();
}

enum NfcDoorTapOutcome {
  openedLocal,
  openedRemote,
  fallbackQr,
  unauthorized,
  debounced,
  failed,
}

class NfcDoorTapResult {
  const NfcDoorTapResult({
    required this.outcome,
    required this.message,
    this.qrCredential,
  });

  final NfcDoorTapOutcome outcome;
  final String message;
  final Sc500QrCredential? qrCredential;
}

class NfcRemoteOpenAttempt {
  const NfcRemoteOpenAttempt({
    required this.ok,
    required this.message,
    this.unauthorized = false,
  });

  final bool ok;
  final String message;
  final bool unauthorized;
}

/// 3 katmanlı pasif NFC kapı açma yürütücüsü:
///   1) Debounce (4 sn)
///   2) Yerel Wi-Fi (LOCALCTRL v2/v3, internetsiz)
///   3) Uzak HTTPS (internet varken)
///   4) Tam çevrimdışı yedek (önbellekteki SC500D TOTP QR)
class NfcDoorTapOrchestrator {
  NfcDoorTapOrchestrator({
    NfcDoorTapDebouncer? debouncer,
    required this.tryOpenLocal,
    required this.tryOpenRemote,
    required this.loadOfflineQrCredential,
  }) : debouncer = debouncer ?? NfcDoorTapDebouncer();

  final NfcDoorTapDebouncer debouncer;
  final Future<bool> Function(NfcDoorTagPayload tag) tryOpenLocal;
  final Future<NfcRemoteOpenAttempt> Function(NfcDoorTagPayload tag)
      tryOpenRemote;
  final Future<Sc500QrCredential?> Function(NfcDoorTagPayload tag)
      loadOfflineQrCredential;

  Future<NfcDoorTapResult> execute(
    NfcDoorTagPayload tag, {
    DateTime? now,
  }) async {
    if (!debouncer.shouldAllow(tag, now: now)) {
      return const NfcDoorTapResult(
        outcome: NfcDoorTapOutcome.debounced,
        message: 'Kapı komutu az önce gönderildi, lütfen bekleyin.',
      );
    }

    try {
      if (await tryOpenLocal(tag)) {
        return const NfcDoorTapResult(
          outcome: NfcDoorTapOutcome.openedLocal,
          message: 'Kapı yerel ağ üzerinden açıldı.',
        );
      }
    } catch (_) {
      // Yerel yol başarısız: HTTPS'e düş.
    }

    try {
      final remote = await tryOpenRemote(tag);
      if (remote.ok) {
        return NfcDoorTapResult(
          outcome: NfcDoorTapOutcome.openedRemote,
          message: remote.message.isNotEmpty
              ? remote.message
              : 'Kapı açma komutu gönderildi.',
        );
      }
      if (remote.unauthorized) {
        return NfcDoorTapResult(
          outcome: NfcDoorTapOutcome.unauthorized,
          message: remote.message.isNotEmpty
              ? remote.message
              : 'Bu kapıya erişim yetkiniz bulunmuyor.',
        );
      }
    } catch (_) {
      // İnternet yok / sunucuya ulaşılamıyor: çevrimdışı TOTP QR yedeğine geç.
    }

    try {
      final qr = await loadOfflineQrCredential(tag);
      if (qr != null) {
        return NfcDoorTapResult(
          outcome: NfcDoorTapOutcome.fallbackQr,
          message: 'Bağlantı yok; çevrimdışı QR ekranı açılıyor.',
          qrCredential: qr,
        );
      }
    } catch (_) {
      // Önbellek okunamadı.
    }

    debouncer.reset(tag);
    return const NfcDoorTapResult(
      outcome: NfcDoorTapOutcome.failed,
      message: 'Kapı açılamadı. Wi-Fi bağlantınızı kontrol edin.',
    );
  }
}
