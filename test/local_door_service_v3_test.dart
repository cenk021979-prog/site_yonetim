import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:site_kapi_kontrol/models/local_door_access.dart';
import 'package:site_kapi_kontrol/services/local_door_service.dart';

class _FakeV3Device {
  _FakeV3Device._(this.socket, this.doorToken, this.uid);

  final RawDatagramSocket socket;
  final String doorToken;
  final String uid;
  final Set<int> revokedUsers = <int>{};
  String ch = '0123456789abcdef';
  int opens = 0;
  final List<Map<String, dynamic>> received = <Map<String, dynamic>>[];

  int get port => socket.port;

  static Future<_FakeV3Device> start({required String doorToken, required String uid}) async {
    final socket = await RawDatagramSocket.bind(InternetAddress.loopbackIPv4, 0);
    final dev = _FakeV3Device._(socket, doorToken, uid);
    socket.listen(dev._onEvent);
    return dev;
  }

  void _reply(Datagram dg, Map<String, dynamic> body, String nonce) {
    if (nonce.isNotEmpty) body['nonce'] = nonce;
    socket.send(utf8.encode(jsonEncode(body)), dg.address, dg.port);
  }

  void _onEvent(RawSocketEvent event) {
    if (event != RawSocketEvent.read) return;
    final dg = socket.receive();
    if (dg == null) return;
    final doc = jsonDecode(utf8.decode(dg.data)) as Map<String, dynamic>;
    received.add(doc);
    if (doc['action'] != 'open') return;
    final nonce = (doc['nonce'] ?? '').toString();
    final gotCh = (doc['ch'] ?? '').toString();
    final gotSig = (doc['sig'] ?? '').toString();

    if (doc['v'] == 3) {
      final u = int.tryParse((doc['u'] ?? '').toString()) ?? 0;
      if (revokedUsers.contains(u)) {
        _reply(dg, {'ok': false, 'error': 'user_revoked', 'device_uid': uid}, nonce);
        return;
      }
      if (gotCh != ch) {
        _reply(dg, {'ok': false, 'error': 'challenge', 'ch': ch, 'device_uid': uid}, nonce);
        return;
      }
      final uk = LocalDoorService.deriveLocalV3UserKey(doorToken: doorToken, userCode: u);
      final expected = LocalDoorService.localOpenSignatureV3(
        userKey: uk,
        uid: uid,
        challenge: gotCh,
        userCode: u,
      );
      if (expected != gotSig) {
        _reply(dg, {'ok': false, 'error': 'unauthorized', 'device_uid': uid}, nonce);
        return;
      }
      opens += 1;
      ch = 'fedcba9876543210';
      _reply(dg, {'ok': true, 'device_uid': uid, 'hw': 'sc500d'}, nonce);
      return;
    }

    // Legacy v2 path
    if (gotCh != ch) {
      _reply(dg, {'ok': false, 'error': 'challenge', 'ch': ch, 'device_uid': uid}, nonce);
      return;
    }
    final expectedV2 = LocalDoorService.localOpenSignature(token: doorToken, uid: uid, challenge: gotCh);
    if (expectedV2 != gotSig) {
      _reply(dg, {'ok': false, 'error': 'unauthorized', 'device_uid': uid}, nonce);
      return;
    }
    opens += 1;
    _reply(dg, {'ok': true, 'device_uid': uid}, nonce);
  }

  void close() => socket.close();
}

void main() {
  test('LOCALCTRL_V3 shared vectors match kapi_qr/test_vectors/localctrl_v3.json', () {
    final raw = File('kapi_qr/test_vectors/localctrl_v3.json').readAsStringSync();
    final data = jsonDecode(raw) as Map<String, dynamic>;
    expect(data['version'], 3);
    for (final v in data['vectors'] as List<dynamic>) {
      final m = v as Map<String, dynamic>;
      final uk = LocalDoorService.deriveLocalV3UserKey(
        doorToken: m['door_token'] as String,
        userCode: (m['user_code'] as num).toInt(),
      );
      expect(uk, m['expected_user_key'], reason: '${m['name']} user_key');
      final sig = LocalDoorService.localOpenSignatureV3(
        userKey: uk,
        uid: m['uid'] as String,
        challenge: m['ch'] as String,
        userCode: (m['user_code'] as num).toInt(),
        action: m['action'] as String,
      );
      expect(sig, m['expected_sig'], reason: '${m['name']} sig');
    }
  });

  group('LOCALCTRL_V3 UDP negotiation & revocation', () {
    const doorToken = 'f4testtoken0123456789abcdef0123456789abcdef012345';
    const uid = 'SC500D_R11033';
    const userCode = 77;
    late _FakeV3Device device;
    final service = LocalDoorService();

    setUp(() async {
      LocalDoorService.targetFilter = (ip) => ip == '127.0.0.1';
      service.clearCache();
      device = await _FakeV3Device.start(doorToken: doorToken, uid: uid);
    });

    tearDown(() {
      device.close();
      service.clearCache();
      LocalDoorService.targetFilter = LocalDoorService.isPrivateLanAddress;
    });

    test('beacon proto [2, 3] + userKey sends v3 packet without token or userKey', () async {
      final uk = LocalDoorService.deriveLocalV3UserKey(doorToken: doorToken, userCode: userCode);
      service.putDeviceForTest(CachedDeviceLocation(
        deviceUid: uid,
        ip: '127.0.0.1',
        port: device.port,
        lastSeen: DateTime.now(),
        challenge: device.ch,
        supportedProtos: const [2, 3],
      ));

      final access = LocalDoorAccess(
        deviceUid: uid,
        token: '',
        ip: '127.0.0.1',
        port: device.port,
        updatedAt: DateTime.now(),
        proto: 3,
        userCode: userCode,
        userKey: uk,
      );

      final res = await service.openDoor(access);
      expect(res.ok, isTrue);
      expect(device.opens, 1);
      final pkt = device.received.first;
      expect(pkt['v'], 3);
      expect(pkt['u'], '$userCode');
      expect(pkt.containsKey('token'), isFalse);
      expect(pkt.containsKey('user_key'), isFalse);
      expect(jsonEncode(pkt).contains(uk), isFalse);
    });

    test('beacon without proto falls back to v2 even when userKey is present', () async {
      final uk = LocalDoorService.deriveLocalV3UserKey(doorToken: doorToken, userCode: userCode);
      service.putDeviceForTest(CachedDeviceLocation(
        deviceUid: uid,
        ip: '127.0.0.1',
        port: device.port,
        lastSeen: DateTime.now(),
        challenge: device.ch,
      ));

      final access = LocalDoorAccess(
        deviceUid: uid,
        token: doorToken,
        ip: '127.0.0.1',
        port: device.port,
        updatedAt: DateTime.now(),
        proto: 3,
        userCode: userCode,
        userKey: uk,
      );

      final res = await service.openDoor(access);
      expect(res.ok, isTrue);
      expect(device.opens, 1);
      final pkt = device.received.first;
      expect(pkt.containsKey('v'), isFalse);
      expect(pkt.containsKey('u'), isFalse);
    });

    test('user_revoked reply stops immediately without retry loop', () async {
      device.revokedUsers.add(userCode);
      final uk = LocalDoorService.deriveLocalV3UserKey(doorToken: doorToken, userCode: userCode);
      service.putDeviceForTest(CachedDeviceLocation(
        deviceUid: uid,
        ip: '127.0.0.1',
        port: device.port,
        lastSeen: DateTime.now(),
        challenge: device.ch,
        supportedProtos: const [2, 3],
      ));

      final access = LocalDoorAccess(
        deviceUid: uid,
        token: '',
        ip: '127.0.0.1',
        port: device.port,
        updatedAt: DateTime.now(),
        proto: 3,
        userCode: userCode,
        userKey: uk,
      );

      final res = await service.openDoor(access);
      expect(res.ok, isFalse);
      expect(device.opens, 0);
      expect(device.received.length, lessThanOrEqualTo(2));
    });
  });
}
