class SC500Device {
  final String sn;
  final String model;
  final String firmware;
  final String lastIp;
  final bool online;
  final int syncedVersion;
  final String lastSeen;
  final Map<String, dynamic> devinfo;

  const SC500Device({
    required this.sn,
    required this.model,
    required this.firmware,
    required this.lastIp,
    required this.online,
    required this.syncedVersion,
    required this.lastSeen,
    required this.devinfo,
  });

  factory SC500Device.fromJson(Map<String, dynamic> json) {
    return SC500Device(
      sn: (json['sn'] ?? '').toString(),
      model: (json['model'] ?? '').toString(),
      firmware: (json['firmware'] ?? '').toString(),
      lastIp: (json['last_ip'] ?? '').toString(),
      online: json['online'] == true || json['online'] == 1,
      syncedVersion: (json['synced_version'] as num?)?.toInt() ?? 0,
      lastSeen: (json['last_seen'] ?? '').toString(),
      devinfo: (json['devinfo'] as Map<String, dynamic>?) ?? const {},
    );
  }
}

class SC500User {
  final int enrollid;
  final String name;
  final String cardNo;
  final String pin;
  final int admin;
  final String validFrom;
  final String validTo;
  final bool enabled;
  final bool qrEnabled;
  final bool hasPhoto;
  final bool hasCard;
  final bool hasPin;
  final int weekzone;
  final String apartment;
  final String phone;
  final String plateNo;
  final String roleLabel;
  final String notes;
  final int version;
  final int accessCount;
  final String lastAccessAt;

  const SC500User({
    required this.enrollid,
    required this.name,
    this.cardNo = '',
    this.pin = '',
    this.admin = 0,
    this.validFrom = '2020-01-01 00:00:00',
    this.validTo = '2099-12-31 23:59:59',
    this.enabled = true,
    this.qrEnabled = true,
    this.hasPhoto = false,
    this.hasCard = false,
    this.hasPin = false,
    this.weekzone = 1,
    this.apartment = '',
    this.phone = '',
    this.plateNo = '',
    this.roleLabel = 'Sakin',
    this.notes = '',
    this.version = 0,
    this.accessCount = 0,
    this.lastAccessAt = '',
  });

  factory SC500User.fromJson(Map<String, dynamic> json) {
    return SC500User(
      enrollid: (json['enrollid'] as num).toInt(),
      name: (json['name'] ?? '').toString(),
      cardNo: (json['card_no'] ?? '').toString(),
      pin: (json['pin'] ?? '').toString(),
      admin: (json['admin'] as num?)?.toInt() ?? 0,
      validFrom: (json['valid_from'] ?? '2020-01-01 00:00:00').toString(),
      validTo: (json['valid_to'] ?? '2099-12-31 23:59:59').toString(),
      enabled: json['enabled'] == true || json['enabled'] == 1,
      qrEnabled: json['qr_enabled'] != false && json['qr_enabled'] != 0,
      hasPhoto: json['has_photo'] == true,
      hasCard: json['has_card'] == true,
      hasPin: json['has_pin'] == true,
      weekzone: (json['weekzone'] as num?)?.toInt() ?? 1,
      apartment: (json['apartment'] ?? '').toString(),
      phone: (json['phone'] ?? '').toString(),
      plateNo: (json['plate_no'] ?? '').toString(),
      roleLabel: (json['role_label'] ?? 'Sakin').toString(),
      notes: (json['notes'] ?? '').toString(),
      version: (json['version'] as num?)?.toInt() ?? 0,
      accessCount: (json['access_count'] as num?)?.toInt() ?? 0,
      lastAccessAt: (json['last_access_at'] ?? '').toString(),
    );
  }

  Map<String, dynamic> toUpsertJson({String? photoBase64, bool clearPhoto = false}) {
    return {
      'enrollid': enrollid,
      'name': name,
      'card_no': cardNo,
      'pin': pin,
      'admin': admin,
      'valid_from': validFrom,
      'valid_to': validTo,
      'enabled': enabled,
      'qr_enabled': qrEnabled,
      'weekzone': weekzone,
      'apartment': apartment,
      'phone': phone,
      'plate_no': plateNo,
      'role_label': roleLabel,
      'notes': notes,
      if (photoBase64 != null) 'photo_b64': photoBase64,
      if (clearPhoto) 'clear_photo': true,
    };
  }
}

class SC500Event {
  final int id;
  final String eventUid;
  final String eventTime;
  final String sn;
  final String kind;
  final int enrollid;
  final int mode;
  final int? access;
  final String source;
  final String detail;
  final String photoPath;
  final bool synced;

  const SC500Event({
    required this.id,
    required this.eventUid,
    required this.eventTime,
    required this.sn,
    required this.kind,
    required this.enrollid,
    required this.mode,
    required this.access,
    required this.source,
    required this.detail,
    required this.photoPath,
    required this.synced,
  });

  factory SC500Event.fromJson(Map<String, dynamic> json) {
    return SC500Event(
      id: (json['id'] as num?)?.toInt() ?? 0,
      eventUid: (json['event_uid'] ?? '').toString(),
      eventTime: (json['event_time'] ?? '').toString(),
      sn: (json['sn'] ?? '').toString(),
      kind: (json['kind'] ?? '').toString(),
      enrollid: (json['enrollid'] as num?)?.toInt() ?? 0,
      mode: (json['mode'] as num?)?.toInt() ?? 0,
      access: (json['access'] as num?)?.toInt(),
      source: (json['source'] ?? '').toString(),
      detail: (json['detail'] ?? '').toString(),
      photoPath: (json['photo_path'] ?? '').toString(),
      synced: json['synced'] == true || json['synced'] == 1,
    );
  }
}

class TotpQrData {
  final String qr;
  final int enrollid;
  final int step;
  final int period;
  final int remainingSec;

  const TotpQrData({
    required this.qr,
    required this.enrollid,
    required this.step,
    required this.period,
    required this.remainingSec,
  });

  factory TotpQrData.fromJson(Map<String, dynamic> json) {
    return TotpQrData(
      qr: (json['qr'] ?? '').toString(),
      enrollid: (json['enrollid'] as num?)?.toInt() ?? 0,
      step: (json['step'] as num?)?.toInt() ?? 0,
      period: (json['period'] as num?)?.toInt() ?? 30,
      remainingSec: (json['remaining_sec'] as num?)?.toInt() ?? 30,
    );
  }
}
