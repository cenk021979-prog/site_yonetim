import 'package:flutter_test/flutter_test.dart';
import 'package:site_kapi_kontrol/services/deep_link_service.dart';
import 'package:site_kapi_kontrol/services/nfc_door_tag_service.dart';
import 'package:site_kapi_kontrol/services/sc500_qr_service.dart';

void main() {
  const sampleCred = Sc500QrCredential(
    siteCode: 1001,
    siteName: 'Gül Sitesi',
    enrollid: 101,
    kind: 'resident',
    secret: '00112233445566778899aabbccddeeff00112233',
    step: 30,
    doors: <Sc500DoorRef>[
      Sc500DoorRef(doorId: 5, doorName: 'Ana Kapı', localUid: 'SC500D_R11033'),
    ],
  );

  group('NfcDoorTagPayload', () {
    test('buildUri produces zero-secret canonical HTTPS URI', () {
      const tag = NfcDoorTagPayload(
        siteCode: 1001,
        doorId: 5,
        localUid: 'sc500d_r11033',
      );
      final uri = tag.buildUri();
      expect(
        uri.toString(),
        'https://api.gudeteknoloji.com.tr/nfc/door?s=1001&d=5&u=SC500D_R11033',
      );
      expect(uri.queryParameters.keys, containsAll(['s', 'd', 'u']));
      expect(uri.queryParameters.containsKey('token'), isFalse);
      expect(uri.queryParameters.containsKey('secret'), isFalse);
    });

    test('tryParseUri accepts valid URIs (with or without u) and rejects invalid/foreign ones', () {
      final ok = NfcDoorTagPayload.tryParseUri(
        Uri.parse('https://api.gudeteknoloji.com.tr/nfc/door?s=1001&d=5&u=SC500D_R11033'),
      );
      expect(ok?.siteCode, 1001);
      expect(ok?.doorId, 5);
      expect(ok?.localUid, 'SC500D_R11033');

      final noUid = NfcDoorTagPayload.tryParseUri(
        Uri.parse('https://api.gudeteknoloji.com.tr/nfc/door?s=1001&d=5'),
      );
      expect(noUid?.doorId, 5);
      expect(noUid?.localUid, isNull);

      for (final bad in [
        'http://api.gudeteknoloji.com.tr/nfc/door?s=1001&d=5',
        'https://evil.example/nfc/door?s=1001&d=5',
        'https://api.gudeteknoloji.com.tr/other?s=1001&d=5',
        'https://api.gudeteknoloji.com.tr/nfc/door?s=0&d=5',
        'https://api.gudeteknoloji.com.tr/nfc/door?s=abc&d=5',
        'https://api.gudeteknoloji.com.tr/nfc/door?s=1001&d=5&u=BAD!UID',
      ]) {
        expect(NfcDoorTagPayload.tryParseUri(Uri.parse(bad)), isNull, reason: bad);
      }
    });
  });

  test('DeepLinkService.parseUri recognizes canonical NFC HTTPS link and rejects other HTTPS', () {
    final action = DeepLinkService.parseUri(
      Uri.parse('https://api.gudeteknoloji.com.tr/nfc/door?s=1001&d=5&u=SC500D_R11033'),
    );
    expect(action?.type, DeepLinkActionType.nfcTapDoor);
    expect(action?.siteCode, 1001);
    expect(action?.doorId, 5);
    expect(action?.localUid, 'SC500D_R11033');
    expect(action?.opensDoor, isTrue);

    expect(
      DeepLinkService.parseUri(Uri.parse('https://api.gudeteknoloji.com.tr/health')),
      isNull,
    );
  });

  test('NfcDoorTapDebouncer blocks double tap inside 4s window', () {
    final debouncer = NfcDoorTapDebouncer(window: const Duration(seconds: 4));
    const tag = NfcDoorTagPayload(siteCode: 1001, doorId: 5);
    final t0 = DateTime(2026, 12, 31, 12, 0, 0);

    expect(debouncer.shouldAllow(tag, now: t0), isTrue);
    expect(debouncer.shouldAllow(tag, now: t0.add(const Duration(seconds: 2))), isFalse);
    expect(debouncer.shouldAllow(tag, now: t0.add(const Duration(seconds: 4))), isTrue);
  });

  group('NfcDoorTapOrchestrator 3-tier fallback', () {
    const tag = NfcDoorTagPayload(siteCode: 1001, doorId: 5, localUid: 'SC500D_R11033');

    test('Tier 1: opens locally without calling HTTPS or QR', () async {
      var remoteCalled = false;
      var qrCalled = false;
      final orch = NfcDoorTapOrchestrator(
        tryOpenLocal: (_) async => true,
        tryOpenRemote: (_) async {
          remoteCalled = true;
          return const NfcRemoteOpenAttempt(ok: true, message: 'remote');
        },
        loadOfflineQrCredential: (_) async {
          qrCalled = true;
          return sampleCred;
        },
      );
      final res = await orch.execute(tag);
      expect(res.outcome, NfcDoorTapOutcome.openedLocal);
      expect(remoteCalled, isFalse);
      expect(qrCalled, isFalse);
    });

    test('Tier 2: falls back to HTTPS when local fails', () async {
      final orch = NfcDoorTapOrchestrator(
        tryOpenLocal: (_) async => false,
        tryOpenRemote: (_) async => const NfcRemoteOpenAttempt(ok: true, message: 'OK'),
        loadOfflineQrCredential: (_) async => sampleCred,
      );
      final res = await orch.execute(tag);
      expect(res.outcome, NfcDoorTapOutcome.openedRemote);
    });

    test('Tier 2 unauthorized does NOT fall back to offline QR', () async {
      var qrCalled = false;
      final orch = NfcDoorTapOrchestrator(
        tryOpenLocal: (_) async => false,
        tryOpenRemote: (_) async => const NfcRemoteOpenAttempt(
          ok: false,
          message: 'Yetkisiz',
          unauthorized: true,
        ),
        loadOfflineQrCredential: (_) async {
          qrCalled = true;
          return sampleCred;
        },
      );
      final res = await orch.execute(tag);
      expect(res.outcome, NfcDoorTapOutcome.unauthorized);
      expect(qrCalled, isFalse);
    });

    test('Tier 3: falls back to offline TOTP QR when both local and HTTPS fail', () async {
      final orch = NfcDoorTapOrchestrator(
        tryOpenLocal: (_) async => false,
        tryOpenRemote: (_) async => throw Exception('offline'),
        loadOfflineQrCredential: (_) async => sampleCred,
      );
      final res = await orch.execute(tag);
      expect(res.outcome, NfcDoorTapOutcome.fallbackQr);
      expect(res.qrCredential?.enrollid, 101);
    });

    test('failed tap clears debounce so user can retry immediately', () async {
      final debouncer = NfcDoorTapDebouncer(window: const Duration(seconds: 4));
      final t0 = DateTime(2026, 12, 31, 12, 0, 0);
      final orch = NfcDoorTapOrchestrator(
        debouncer: debouncer,
        tryOpenLocal: (_) async => false,
        tryOpenRemote: (_) async => throw Exception('offline'),
        loadOfflineQrCredential: (_) async => null,
      );
      final first = await orch.execute(tag, now: t0);
      expect(first.outcome, NfcDoorTapOutcome.failed);
      final retry = await orch.execute(tag, now: t0.add(const Duration(seconds: 1)));
      expect(retry.outcome, NfcDoorTapOutcome.failed);
    });
  });
}
