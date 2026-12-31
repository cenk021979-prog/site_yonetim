class LocalDoorAccess {
  const LocalDoorAccess({
    required this.deviceUid,
    required this.token,
    required this.ip,
    required this.port,
    required this.updatedAt,
    this.proto,
    this.userCode,
    this.userKey,
  });

  final String deviceUid;
  final String token;
  final String? ip;
  final int port;
  final DateTime updatedAt;
  final int? proto;
  final int? userCode;
  final String? userKey;

  /// Yerel kontrol anahtarının (token) önbellekte güvenle tutulabileceği süre.
  /// Sunucu üyelik/izin kalkınca token'ı döndürdüğü için eski kopya uzun süre tutulmaz.
  static const Duration cacheValidity = Duration(hours: 24);

  /// Yerel açma için token şarttır (C4): token boşsa yerel kontrol KAPALI sayılır.
  bool get hasToken => token.trim().isNotEmpty;

  /// LOCALCTRL v3 için kişiye özel türetilmiş anahtar ve kullanıcı kodu hazır mı?
  bool get hasV3Credentials =>
      (userKey ?? '').trim().isNotEmpty && (userCode ?? 0) > 0;

  /// Kayıt, [now] anında önbellekte tutulmaya/kullanılmaya uygun mu?
  /// (cihaz kimliği + token veya v3 kimliği dolu ve [cacheValidity] içinde güncellenmiş)
  bool isUsableAt(DateTime now) {
    if (deviceUid.trim().isEmpty || (!hasToken && !hasV3Credentials)) {
      return false;
    }
    final age = now.difference(updatedAt);
    // Gelecekteki bir damga (saat oynatma) güvenilmez sayılır.
    if (age.isNegative && age.inMinutes < -5) {
      return false;
    }
    return age <= cacheValidity;
  }

  bool get isUsable => isUsableAt(DateTime.now());

  Map<String, dynamic> toJson() {
    final map = <String, dynamic>{
      'device_uid': deviceUid,
      'token': token,
      'ip': ip,
      'port': port,
      'updated_at': updatedAt.toIso8601String(),
    };
    if (proto != null) map['proto'] = proto;
    if (userCode != null) map['user_code'] = userCode;
    if (userKey != null) map['user_key'] = userKey;
    return map;
  }

  factory LocalDoorAccess.fromJson(Map<String, dynamic> json) {
    final rawProto = json['proto'];
    final rawUserCode = json['user_code'];
    final rawUserKey = json['user_key']?.toString().trim();
    return LocalDoorAccess(
      deviceUid: (json['device_uid'] ?? '').toString(),
      token: (json['token'] ?? '').toString(),
      ip: (json['ip'] ?? '').toString().trim().isEmpty
          ? null
          : (json['ip'] ?? '').toString(),
      port: (json['port'] as num?)?.toInt() ?? 8765,
      updatedAt:
          DateTime.tryParse((json['updated_at'] ?? '').toString()) ??
          DateTime.fromMillisecondsSinceEpoch(0),
      proto: rawProto is num ? rawProto.toInt() : null,
      userCode: rawUserCode is num ? rawUserCode.toInt() : null,
      userKey: (rawUserKey != null && rawUserKey.isNotEmpty) ? rawUserKey : null,
    );
  }
}
