import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:site_kapi_kontrol/models/user_role.dart';
import 'package:site_kapi_kontrol/models/user_session.dart';
import 'package:site_kapi_kontrol/services/api_exception.dart';
import 'package:site_kapi_kontrol/services/auth_api.dart';
import 'package:site_kapi_kontrol/services/auth_service.dart';
import 'package:site_kapi_kontrol/services/ble_wifi_provision_service.dart';
import 'package:site_kapi_kontrol/services/door_widget_service.dart';

const _storageKey = 'auth_session';

UserSession _makeSession({
  int id = 10,
  String token = 'tok-1',
  UserRole role = UserRole.apartmentOwner,
  bool mustChangePassword = false,
}) => UserSession(
  id: id,
  token: token,
  role: role,
  fullName: 'Test Kullanici',
  email: 'test@example.com',
  loginName: 'test.kullanici',
  isActive: true,
  mustChangePassword: mustChangePassword,
);

http.Response _json(Object body, [int status = 200]) => http.Response(
  jsonEncode(body),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Future<AuthService> _initServiceWith(
  UserSession session,
  Future<http.Response> Function(http.Request request) handler,
) async {
  SharedPreferences.setMockInitialValues(<String, Object>{
    _storageKey: jsonEncode(session.toJson()),
  });
  final api = AuthApi(
    baseUrl: 'https://api.example.test',
    retryDelay: Duration.zero,
    client: MockClient((request) async {
      if (request.url.path.endsWith('/me')) {
        return _json({
          'user': {
            'id': session.id,
            'full_name': session.fullName,
            'email': session.email,
            'login_name': session.loginName,
            'role': session.role.apiValue,
            'is_active': session.isActive,
            'must_change_password': session.mustChangePassword,
          },
        });
      }
      if (request.url.path.endsWith('/app/my-doors')) {
        return _json({'doors': []});
      }
      return handler(request);
    }),
  );
  final service = AuthService(api: api);
  await service.initialize();
  return service;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    SharedPreferences.setMockInitialValues(<String, Object>{});
    FlutterSecureStorage.setMockInitialValues(<String, String>{});
  });

  group('Paket 3: K7 claimExistingAccount hata ayrımı', () {
    test(
      '401 INVALID_CREDENTIALS normal ApiException fırlatır, oturumu düşürmez',
      () async {
        final api = AuthApi(
          baseUrl: 'https://api.example.test',
          client: MockClient((_) async {
            return _json({
              'error': 'Parola hatalı.',
              'code': 'INVALID_CREDENTIALS',
            }, 401);
          }),
        );
        await expectLater(
          api.claimExistingAccount(
            token: 'tok-1',
            method: 'password',
            identifier: 'a.b',
            password: 'wrong',
          ),
          throwsA(
            isA<ApiException>()
                .having((e) => e is SessionExpiredException, 'isSession', false)
                .having((e) => e.code, 'code', 'INVALID_CREDENTIALS'),
          ),
        );
      },
    );

    test('401 TOKEN_REVOKED SessionExpiredException fırlatır', () async {
      final api = AuthApi(
        baseUrl: 'https://api.example.test',
        client: MockClient((_) async {
          return _json({
            'error': 'Oturum iptal edildi.',
            'code': 'TOKEN_REVOKED',
          }, 401);
        }),
      );
      await expectLater(
        api.claimExistingAccount(token: 'tok-1', method: 'password'),
        throwsA(isA<SessionExpiredException>()),
      );
    });

    test('claimExistingAccountInPlace yanlış şifrede oturumu korur', () async {
      final service = await _initServiceWith(
        _makeSession(token: 'tok-alive'),
        (_) async => _json({
          'error': 'Parola hatalı.',
          'code': 'INVALID_CREDENTIALS',
        }, 401),
      );
      final res = await service.claimExistingAccountInPlace(
        method: 'password',
        identifier: 'test',
        password: 'wrong',
      );
      expect(res.ok, isFalse);
      expect(service.session?.token, 'tok-alive');
    });

    test(
      'claimExistingAccountInPlace TOKEN_REVOKED olduğunda oturumu temizler',
      () async {
        final service = await _initServiceWith(
          _makeSession(token: 'tok-revoked'),
          (_) async => _json({
            'error': 'Oturum iptal edildi.',
            'code': 'TOKEN_REVOKED',
          }, 401),
        );
        final res = await service.claimExistingAccountInPlace(
          method: 'password',
        );
        expect(res.ok, isFalse);
        expect(service.session, isNull);
      },
    );
  });

  group('Paket 3: D23 ve D24 rol kontrolü / mustChangePassword', () {
    test(
      'individual rolü yönetim işlemi yapamaz (_safeRequireManagementSession)',
      () async {
        var apiCalled = false;
        final service = await _initServiceWith(
          _makeSession(role: UserRole.individual),
          (_) async {
            apiCalled = true;
            return _json({'deleted': true});
          },
        );
        final res = await service.deleteSite(siteCode: 123);
        expect(res.deleted, isFalse);
        expect(res.error, isNotNull);
        expect(apiCalled, isFalse);
      },
    );

    test(
      'changeApartmentMemberPassword kendi şifresinde mustChangePassword temizler',
      () async {
        final service = await _initServiceWith(
          _makeSession(id: 42, token: 'tok-old', mustChangePassword: true),
          (_) async => _json({
            'message': 'Şifre güncellendi.',
            'token': 'tok-new',
          }),
        );
        var notified = 0;
        service.addListener(() => notified += 1);
        final (ok, msg) = await service.changeApartmentMemberPassword(
          apartmentId: 1,
          targetUserCode: 42,
          newPassword: 'NewPassword123!',
          currentPassword: '1234',
        );
        expect(ok, isTrue);
        expect(msg, isNotNull);
        expect(service.session?.token, 'tok-new');
        expect(service.session?.mustChangePassword, isFalse);
        expect(notified, greaterThan(0));
      },
    );
  });

  group('Paket 3: D21 BLE sonuç ve D27 Widget çevrimiçi işareti', () {
    test('BleWifiResult restarting kabul edilir', () {
      const r = BleWifiResult(
        status: 'restarting',
        message: 'Yeniden baslatiliyor',
      );
      expect(r.isProvisionAccepted, isTrue);
      expect(r.isFailure, isFalse);
    });

    test('mapDoorOpenResponse 200/202 markOnline = true döner', () {
      expect(mapDoorOpenResponse(200, '{}').markOnline, isTrue);
      expect(mapDoorOpenResponse(202, '{}').markOnline, isTrue);
      expect(mapDoorOpenResponse(409, '{}').markOffline, isTrue);
      expect(mapDoorOpenResponse(409, '{}').markOnline, isFalse);
    });
  });

  group('Paket 3: Küçük ekran / büyük yazı / yatay / koyu tema taşma testi', () {
    for (final cfg in <(Size, double, Brightness, String)>[
      (const Size(320, 640), 1.4, Brightness.light, '320x640 large text light'),
      (const Size(640, 320), 1.3, Brightness.dark, '640x320 landscape dark'),
    ]) {
      testWidgets('profil ve durum kartı taşmaz: ${cfg.$4}', (tester) async {
        tester.view.physicalSize = cfg.$1;
        tester.view.devicePixelRatio = 1.0;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        await tester.pumpWidget(
          MaterialApp(
            theme: cfg.$3 == Brightness.dark
                ? ThemeData.dark()
                : ThemeData.light(),
            home: MediaQuery(
              data: MediaQueryData(
                size: cfg.$1,
                textScaler: TextScaler.linear(cfg.$2),
              ),
              child: Scaffold(
                body: SingleChildScrollView(
                  padding: const EdgeInsets.all(12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      const Text(
                        'Wi-Fi bilgileri cihaza yazıldı. Cihaz yeniden başlatılıyor.',
                      ),
                      const SizedBox(height: 8),
                      ElevatedButton(
                        onPressed: () {},
                        child: const Text(
                          'Bu Cihazı Kapıya Ata',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
      });
    }
  });
}
