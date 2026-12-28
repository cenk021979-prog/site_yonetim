import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:site_kapi_kontrol/models/user_role.dart';
import 'package:site_kapi_kontrol/models/user_session.dart';
import 'package:site_kapi_kontrol/services/auth_api.dart';
import 'package:site_kapi_kontrol/services/auth_service.dart';

const _storageKey = 'auth_session';

UserSession _initialSession() => const UserSession(
  id: 5,
  fullName: 'Ali Veli',
  email: 'ali@example.com',
  loginName: 'ali.veli',
  role: UserRole.individual,
  isActive: true,
  token: 'tok-old',
);

http.Response _json(Object body, [int status = 200]) => http.Response(
  jsonEncode(body),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({
      _storageKey: jsonEncode(_initialSession().toJson()),
    });
  });

  test('GET /me yeni token dondurdugunde oturum ve guvenli depo guncellenir', () async {
    var meCalls = 0;
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/me') {
        meCalls += 1;
        return _json({
          'user': {
            'id': 5,
            'full_name': 'Ali Veli',
            'email': 'ali@example.com',
            'login_name': 'ali.veli',
            'role': 'individual',
            'is_active': true,
          },
          'token': 'tok-new',
        });
      }
      return _json({'doors': []});
    });

    final service = AuthService(
      api: AuthApi(baseUrl: 'https://api.example.test', client: client),
    );
    var notified = 0;
    service.addListener(() => notified += 1);

    await service.initialize();
    await service.refreshSession(force: true);

    expect(meCalls, greaterThanOrEqualTo(1));
    expect(service.session?.token, 'tok-new');
    expect(notified, greaterThanOrEqualTo(1));

    const storage = FlutterSecureStorage();
    final storedRaw = await storage.read(key: _storageKey);
    expect(storedRaw, isNotNull);
    final stored = jsonDecode(storedRaw!) as Map<String, dynamic>;
    expect(stored['token'], 'tok-new');
  });

  test('GET /me token dondurmediginde mevcut token korunur', () async {
    final client = MockClient((request) async {
      if (request.method == 'GET' && request.url.path == '/me') {
        return _json({
          'user': {
            'id': 5,
            'full_name': 'Ali Veli',
            'email': 'ali@example.com',
            'login_name': 'ali.veli',
            'role': 'individual',
            'is_active': true,
          },
        });
      }
      return _json({'doors': []});
    });

    final service = AuthService(
      api: AuthApi(baseUrl: 'https://api.example.test', client: client),
    );

    await service.initialize();
    await service.refreshSession(force: true);

    expect(service.session?.token, 'tok-old');

    const storage = FlutterSecureStorage();
    final storedRaw = await storage.read(key: _storageKey);
    final stored = jsonDecode(storedRaw!) as Map<String, dynamic>;
    expect(stored['token'], 'tok-old');
  });
}
