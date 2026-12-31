import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:site_kapi_kontrol/services/sc500_qr_service.dart';

class _MemoryStorage implements Sc500SecureStorage {
  final Map<String, String> _map = <String, String>{};

  @override
  Future<String?> read({required String key}) async => _map[key];

  @override
  Future<void> write({required String key, required String value}) async {
    _map[key] = value;
  }

  @override
  Future<void> delete({required String key}) async {
    _map.remove(key);
  }
}

void main() {
  group('F3: GQ1 TOTP QR cross-language vectors', () {
    test('matches kapi_qr/test_vectors/gq1.json bit-for-bit', () {
      final file = File('kapi_qr/test_vectors/gq1.json');
      expect(file.existsSync(), isTrue, reason: 'gq1.json bulunamadı');
      final data = jsonDecode(file.readAsStringSync()) as Map<String, dynamic>;
      expect(data['format'], 'GQ1');
      final period = (data['period_seconds'] as num).toInt();
      final vectors = (data['vectors'] as List).cast<Map<String, dynamic>>();
      for (final v in vectors) {
        final generated = generateGq1Qr(
          secret: v['secret'] as String,
          siteCode: (v['site_code'] as num).toInt(),
          enrollid: (v['enrollid'] as num).toInt(),
          step: (v['step'] as num).toInt(),
          periodSeconds: period,
        );
        expect(generated.qr, v['expected_qr'], reason: v['name'] as String);
      }
    });
  });

  group('F3: Sc500QrService', () {
    final samplePayload = <String, dynamic>{
      'items': [
        <String, dynamic>{
          'site_code': 1001,
          'site_name': 'Gül Sitesi',
          'enrollid': 101,
          'kind': 'resident',
          'secret': '00112233445566778899aabbccddeeff00112233',
          'step': 30,
          'format': 'GQ1',
          'valid_from': '2026-01-01T00:00:00Z',
          'valid_to': null,
          'doors': [
            <String, dynamic>{
              'door_id': 5,
              'door_name': 'Ana Kapı',
              'local_uid': 'SC500D_R11033',
            },
          ],
        },
      ],
    };

    test('fetches from server, caches securely, survives offline and clears on revoke', () async {
      final storage = _MemoryStorage();
      final service = Sc500QrService(storage: storage);

      // 1. Fetch online
      final okClient = MockClient((req) async {
        expect(req.url.path, '/app/sc500/credentials');
        expect(req.headers['Authorization'], 'Bearer test-jwt');
        return http.Response(
          jsonEncode(samplePayload),
          200,
          headers: <String, String>{'content-type': 'application/json; charset=utf-8'},
        );
      });
      final fetched = await service.refreshFromServer(
        baseUri: Uri.parse('https://api.gudeteknoloji.com.tr'),
        accessToken: 'test-jwt',
        client: okClient,
      );
      expect(fetched.length, 1);
      expect(fetched.first.enrollid, 101);

      // 2. Lookup by door works offline
      final forDoor = await service.credentialForDoor(5);
      expect(forDoor, isNotNull);
      expect(forDoor!.siteCode, 1001);
      expect(await service.credentialForDoor(999), isNull);

      // 3. Network failure preserves cached credentials
      final offlineClient = MockClient((_) async => throw const SocketException('offline'));
      final kept = await service.refreshFromServer(
        baseUri: Uri.parse('https://api.gudeteknoloji.com.tr'),
        accessToken: 'test-jwt',
        client: offlineClient,
      );
      expect(kept.length, 1);

      // 4. Empty list (revoked) wipes local cache
      final emptyClient = MockClient((_) async => http.Response('{"items":[]}', 200));
      final cleared = await service.refreshFromServer(
        baseUri: Uri.parse('https://api.gudeteknoloji.com.tr'),
        accessToken: 'test-jwt',
        client: emptyClient,
      );
      expect(cleared, isEmpty);
      expect(await service.loadCachedCredentials(), isEmpty);
    });

    test('isValidAt enforces both validFrom and validTo bounds', () {
      final cred = Sc500QrCredential(
        siteCode: 1001,
        siteName: 'Gül Sitesi',
        enrollid: 7,
        kind: 'resident',
        secret: '00112233445566778899aabbccddeeff00112233',
        doors: const <Sc500DoorRef>[],
        validFrom: DateTime.utc(2026, 12, 31, 10, 0),
        validTo: DateTime.utc(2026, 12, 31, 12, 0),
      );
      expect(cred.isNotYetValidAt(DateTime.utc(2026, 12, 31, 9, 59)), isTrue);
      expect(cred.isValidAt(DateTime.utc(2026, 12, 31, 9, 59)), isFalse);
      expect(cred.isValidAt(DateTime.utc(2026, 12, 31, 11, 0)), isTrue);
      expect(cred.isExpiredAt(DateTime.utc(2026, 12, 31, 12, 1)), isTrue);
      expect(cred.isValidAt(DateTime.utc(2026, 12, 31, 12, 1)), isFalse);
    });
  });
}
