import 'package:flutter_test/flutter_test.dart';
import 'package:site_kapi_kontrol/services/android_update_service.dart';

void main() {
  group('isValidApkUpdateUrl', () {
    test('yalniz gecerli https URL kabul edilir', () {
      expect(
        isValidApkUpdateUrl('https://api.gudeteknoloji.com.tr/site_yonetim.apk'),
        isTrue,
      );
      expect(
        isValidApkUpdateUrl('  https://example.com/app.apk  '),
        isTrue,
      );
    });

    test('http, bos veya bozuk URL reddedilir', () {
      expect(isValidApkUpdateUrl(null), isFalse);
      expect(isValidApkUpdateUrl(''), isFalse);
      expect(isValidApkUpdateUrl('   '), isFalse);
      expect(
        isValidApkUpdateUrl('http://api.gudeteknoloji.com.tr/site_yonetim.apk'),
        isFalse,
      );
      expect(isValidApkUpdateUrl('https://'), isFalse);
      expect(isValidApkUpdateUrl('market://details?id=x'), isFalse);
    });
  });

  group('verifySha256Hex', () {
    const sample =
        '8bf1dd6e7a23b287ee6e3179c7c921bcba9d38c171674289e8f91baf1826a20e';
    const other =
        '0000000000000000000000000000000000000000000000000000000000000000';

    test('buyuk/kucuk harf duyarsiz eslesir; uyusmazlik reddedilir', () {
      expect(
        verifySha256Hex(actualHex: sample, expectedHex: sample.toUpperCase()),
        isTrue,
      );
      expect(
        verifySha256Hex(actualHex: sample, expectedHex: other),
        isFalse,
      );
    });

    test('beklenen ozet bos veya gecersizse engellemez', () {
      expect(verifySha256Hex(actualHex: sample, expectedHex: null), isTrue);
      expect(verifySha256Hex(actualHex: sample, expectedHex: ''), isTrue);
      expect(verifySha256Hex(actualHex: sample, expectedHex: 'not-hex'), isTrue);
    });
  });
}
