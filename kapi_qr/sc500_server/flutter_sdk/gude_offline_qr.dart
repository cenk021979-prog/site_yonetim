import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'models.dart';

/// Pure-Dart offline 30-second rotating QR generator.
/// Matches Python `qr_auth.py:generate_totp_qr` byte-for-byte:
///   `<PREFIX>30|<enrollid>|<floor(unix_sec / 30)>|<HMAC_SHA256_HEX_12>`
///
/// Works 100% offline on the resident's phone (e.g., underground parking)
/// and is validated instantaneously by the security-booth Local Server.
class GudeOfflineQr {
  static String _hmac12(String secret, String payload) {
    final hmac = Hmac(sha256, utf8.encode(secret));
    final digest = hmac.convert(utf8.encode(payload)).toString();
    return digest.substring(0, 12).toUpperCase();
  }

  static TotpQrData generateTotp30({
    required int enrollid,
    required String secret,
    String prefix = 'GUDE',
    int period = 30,
    DateTime? now,
  }) {
    final ts = (now ?? DateTime.now()).millisecondsSinceEpoch ~/ 1000;
    final step = ts ~/ period;
    final remaining = period - (ts % period);
    final payload = '${prefix}30|$enrollid|$step';
    final sig = _hmac12(secret, payload);
    return TotpQrData(
      qr: '$payload|$sig',
      enrollid: enrollid,
      step: step,
      period: period,
      remainingSec: remaining,
    );
  }
}
