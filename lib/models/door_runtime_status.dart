import 'package:site_kapi_kontrol/models/door_record.dart';

class DoorRuntimeStatus {
  const DoorRuntimeStatus({
    required this.door,
    required this.deviceUid,
    required this.mqttBridgeConnected,
    required this.mqttConnected,
    required this.doorLocked,
    required this.firmwareVersion,
    this.hardwareTarget,
    this.otaStatus,
    this.wifiRssi,
    this.wifiSignalPercent,
    this.localIp,
    this.publicIp,
    required this.localControlPort,
    required this.localControlToken,
    this.localControlProto,
    this.localControlUserCode,
    this.localControlUserKey,
    required this.localControlAvailable,
    required this.lastEvent,
    required this.lastSeenAt,
    this.online,
    this.hw,
  });

  final DoorRecord door;
  final String deviceUid;
  final bool mqttBridgeConnected;
  final bool mqttConnected;
  final bool? doorLocked;
  final String? firmwareVersion;
  final String? hardwareTarget;
  final String? otaStatus;
  final int? wifiRssi;
  final int? wifiSignalPercent;
  final String? localIp;
  final String? publicIp;
  final int? localControlPort;
  final String? localControlToken;
  final int? localControlProto;
  final int? localControlUserCode;
  final String? localControlUserKey;
  final bool localControlAvailable;
  final String? lastEvent;
  final DateTime? lastSeenAt;
  final bool? online;
  final String? hw;

  bool get isCloudOnline => mqttConnected || (hw == 'sc500d' && online == true);

  /// Alan alan değer eşitliği (kapı kaydı dahil). `==` BİLEREK değiştirilmedi; yoklama sonucu
  /// ekrandakiyle aynıysa arayüzü gereksiz yeniden kurmamak için kullanılır.
  bool hasSameFieldsAs(DoorRuntimeStatus other) =>
      identical(this, other) ||
      (door.hasSameFieldsAs(other.door) && _fieldValues == other._fieldValues);

  /// Kapı kaydı dışındaki tüm alanların kaydı (kayıtlar yapısal olarak karşılaştırılır).
  Object get _fieldValues => (
        deviceUid,
        mqttBridgeConnected,
        mqttConnected,
        doorLocked,
        firmwareVersion,
        hardwareTarget,
        otaStatus,
        wifiRssi,
        wifiSignalPercent,
        localIp,
        publicIp,
        localControlPort,
        localControlToken,
        localControlProto,
        localControlUserCode,
        localControlUserKey,
        localControlAvailable,
        lastEvent,
        lastSeenAt,
        online,
        hw,
      );

  String get displayOtaStatus {
    if (otaStatus == null || otaStatus!.trim().isEmpty) return '-';
    final s = otaStatus!.trim().toLowerCase();
    if (s == 'guncel' || s == 'up_to_date' || s == 'guncelleme tamam') {
      return 'Güncel';
    }
    if (s == 'guncelleme indiriliyor' || s == 'indiriliyor') {
      return 'İndiriliyor';
    }
    if (s == 'beklemede') return 'Beklemede';
    if (s.contains('hata') || s.contains('basarisiz') || s.contains('failed')) {
      return 'Hata';
    }
    return otaStatus!;
  }

  bool get commandEnabled =>
      (mqttBridgeConnected && mqttConnected) ||
      (hw == 'sc500d' && online == true) ||
      (localControlAvailable &&
          ((localControlToken ?? '').isNotEmpty ||
              ((localControlUserKey ?? '').isNotEmpty &&
                  (localControlUserCode ?? 0) > 0)));

  factory DoorRuntimeStatus.fromJson(Map<String, dynamic> json) {
    final status = json['device_status'] as Map<String, dynamic>? ?? {};
    final localControl =
        status['local_control'] as Map<String, dynamic>? ?? const {};
    return DoorRuntimeStatus(
      door: DoorRecord.fromJson(json['door'] as Map<String, dynamic>),
      deviceUid: status['device_uid'] as String? ?? '',
      mqttBridgeConnected: status['mqtt_bridge_connected'] as bool? ?? false,
      mqttConnected: status['mqtt_connected'] as bool? ?? false,
      doorLocked: status['door_locked'] as bool?,
      firmwareVersion: status['firmware_version'] as String?,
      hardwareTarget: status['hardware_target'] as String?,
      otaStatus: status['ota_status'] as String?,
      wifiRssi: status['wifi_rssi'] as int?,
      wifiSignalPercent: status['wifi_signal_percent'] as int?,
      localIp:
          localControl['ip'] as String? ?? status['local_ip'] as String?,
      publicIp: status['public_ip'] as String? ?? status['client_ip'] as String?,
      localControlPort:
          localControl['port'] as int? ?? status['local_control_port'] as int?,
      localControlToken: localControl['token'] as String?,
      localControlProto: (localControl['proto'] as num?)?.toInt(),
      localControlUserCode: (localControl['user_code'] as num?)?.toInt(),
      localControlUserKey: localControl['user_key'] as String?,
      localControlAvailable:
          localControl['available'] as bool? ??
          status['local_control_available'] as bool? ??
          false,
      lastEvent: status['last_event'] as String?,
      lastSeenAt: status['last_seen_at'] == null
          ? null
          : DateTime.tryParse(status['last_seen_at'] as String),
      online: status['online'] as bool?,
      hw: status['hw'] as String?,
    );
  }

  /// Cihaz offline olduğunda (sunucu hata dönünce) durumu offline'a işaretler.
  /// Diğer alanlar korunur, sadece bağlantı durumu sıfırlanır.
  DoorRuntimeStatus copyWithOffline() {
    return DoorRuntimeStatus(
      door: door,
      deviceUid: deviceUid,
      mqttBridgeConnected: false,
      mqttConnected: false,
      doorLocked: doorLocked,
      firmwareVersion: firmwareVersion,
      hardwareTarget: hardwareTarget,
      otaStatus: otaStatus,
      wifiRssi: wifiRssi,
      wifiSignalPercent: wifiSignalPercent,
      localIp: localIp,
      publicIp: publicIp,
      localControlPort: localControlPort,
      localControlToken: localControlToken,
      localControlProto: localControlProto,
      localControlUserCode: localControlUserCode,
      localControlUserKey: localControlUserKey,
      localControlAvailable: false,
      lastEvent: lastEvent,
      lastSeenAt: lastSeenAt,
      online: false,
      hw: hw,
    );
  }
}
