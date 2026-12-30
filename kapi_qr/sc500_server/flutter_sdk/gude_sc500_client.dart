import 'dart:async';
import 'dart:convert';
import 'package:http/http.dart' as http;
import 'models.dart';

/// Modular Flutter/Dart client for Gude SC500D Local Bridge (Mobile, Web, Desktop).
class GudeSC500Client {
  final String baseUrl;
  final String? apiKey;
  final http.Client _http;

  GudeSC500Client({
    required String baseUrl,
    this.apiKey,
    http.Client? httpClient,
  })  : baseUrl = baseUrl.endsWith('/') ? baseUrl.substring(0, baseUrl.length - 1) : baseUrl,
        _http = httpClient ?? http.Client();

  Map<String, String> get _headers => {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        if (apiKey != null && apiKey!.isNotEmpty) 'Authorization': 'Bearer $apiKey',
      };

  Uri _uri(String path, [Map<String, String>? query]) {
    return Uri.parse('$baseUrl$path').replace(queryParameters: query);
  }

  Future<Map<String, dynamic>> _get(String path, [Map<String, String>? query]) async {
    final res = await _http.get(_uri(path, query), headers: _headers);
    final body = jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>;
    if (res.statusCode >= 400 || body['ok'] == false) {
      throw Exception(body['error'] ?? 'HTTP ${res.statusCode}');
    }
    return body;
  }

  Future<Map<String, dynamic>> _post(String path, Map<String, dynamic> payload) async {
    final res = await _http.post(_uri(path), headers: _headers, body: jsonEncode(payload));
    final body = jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>;
    if (res.statusCode >= 400 || body['ok'] == false) {
      throw Exception(body['error'] ?? 'HTTP ${res.statusCode}');
    }
    return body;
  }

  Future<Map<String, dynamic>> _delete(String path, [Map<String, String>? query]) async {
    final res = await _http.delete(_uri(path, query), headers: _headers);
    final body = jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>;
    if (res.statusCode >= 400 || body['ok'] == false) {
      throw Exception(body['error'] ?? 'HTTP ${res.statusCode}');
    }
    return body;
  }

  // ---------- Health & Devices ----------

  Future<Map<String, dynamic>> health() => _get('/api/health');

  Future<List<SC500Device>> getDevices() async {
    final res = await _get('/api/devices');
    return (res['devices'] as List).map((e) => SC500Device.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<bool> openDoor({String sn = '', int doorNum = 1, String source = 'flutter_app', String reason = ''}) async {
    final res = await _post('/api/opendoor', {
      'sn': sn,
      'door_num': doorNum,
      'source': source,
      'reason': reason,
    });
    return res['ok'] == true;
  }

  // ---------- Users & Dynamic 30s QR ----------

  Future<List<SC500User>> getUsers() async {
    final res = await _get('/api/users');
    return (res['users'] as List).map((e) => SC500User.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<Map<String, dynamic>> getUserDetail(int enrollid) {
    return _get('/api/users/detail', {'enrollid': '$enrollid'});
  }

  Future<SC500User> saveUser(SC500User user, {String? photoBase64, bool clearPhoto = false}) async {
    final res = await _post('/api/users', user.toUpsertJson(photoBase64: photoBase64, clearPhoto: clearPhoto));
    return SC500User.fromJson(res['user'] as Map<String, dynamic>);
  }

  Future<void> deleteUser(int enrollid) async {
    await _delete('/api/users', {'enrollid': '$enrollid'});
  }

  Future<TotpQrData> getUserTotpQr(int enrollid) async {
    final res = await _get('/api/users/totp_qr', {'enrollid': '$enrollid'});
    return TotpQrData.fromJson(res);
  }

  String userPhotoUrl(int enrollid) {
    final q = {'enrollid': '$enrollid', if (apiKey != null && apiKey!.isNotEmpty) 'api_key': apiKey!};
    return _uri('/api/users/photo', q).toString();
  }

  String qrPngUrl(String qrText, {int scale = 8}) {
    final q = {'text': qrText, 'scale': '$scale', if (apiKey != null && apiKey!.isNotEmpty) 'api_key': apiKey!};
    return _uri('/api/qr/png', q).toString();
  }

  // ---------- Events & Real-Time SSE Stream ----------

  Future<List<SC500Event>> getEvents({int limit = 50, int? enrollid, String? kind, int? sinceId}) async {
    final q = <String, String>{
      'limit': '$limit',
      if (enrollid != null) 'enrollid': '$enrollid',
      if (kind != null && kind.isNotEmpty) 'kind': kind,
      if (sinceId != null) 'since_id': '$sinceId',
    };
    final res = await _get('/api/events', q);
    return (res['events'] as List).map((e) => SC500Event.fromJson(e as Map<String, dynamic>)).toList();
  }

  /// Subscribes to live door/QR/card events over Server-Sent Events (SSE).
  Stream<SC500Event> subscribeEvents() async* {
    final req = http.Request('GET', _uri('/api/stream'))..headers.addAll(_headers);
    final streamed = await _http.send(req);
    if (streamed.statusCode >= 400) {
      throw Exception('SSE connection failed: HTTP ${streamed.statusCode}');
    }
    String currentEvent = '';
    await for (final line in streamed.stream.transform(utf8.decoder).transform(const LineSplitter())) {
      if (line.startsWith('event:')) {
        currentEvent = line.substring(6).trim();
      } else if (line.startsWith('data:') && currentEvent == 'access_event') {
        final raw = line.substring(5).trim();
        if (raw.isNotEmpty) {
          yield SC500Event.fromJson(jsonDecode(raw) as Map<String, dynamic>);
        }
      } else if (line.isEmpty) {
        currentEvent = '';
      }
    }
  }

  // ---------- Device Settings, Lock & Maintenance ----------

  Future<Map<String, dynamic>> getDeviceInfo(String sn) => _get('/api/device/info', {'sn': sn});
  Future<Map<String, dynamic>> updateDeviceInfo(String sn, Map<String, dynamic> changes) =>
      _post('/api/device/info', {'sn': sn, 'changes': changes});
  Future<Map<String, dynamic>> getDeviceLock(String sn) => _get('/api/device/lock', {'sn': sn});
  Future<Map<String, dynamic>> updateDeviceLock(String sn, Map<String, dynamic> changes) =>
      _post('/api/device/lock', {'sn': sn, 'changes': changes});
  Future<Map<String, dynamic>> syncUsers(String sn, {bool forceFull = false}) =>
      _post('/api/sync_users', {'sn': sn, 'force_full': forceFull});
  Future<Map<String, dynamic>> maintenance(String sn, String action) =>
      _post('/api/device/maintenance', {'sn': sn, 'action': action});

  void dispose() => _http.close();
}
