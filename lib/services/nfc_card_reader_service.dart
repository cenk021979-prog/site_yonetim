import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Okunan NFC kart ID'sinin gösterim / kopyalama biçimi.
enum NfcUidFormat {
  hexColon(label: 'HEX (İki Noktalı)', shortLabel: 'HEX :'),
  hexPlain(label: 'HEX (Düz)', shortLabel: 'HEX'),
  hexReversed(label: 'Ters Bayt HEX (LSB)', shortLabel: 'Ters HEX'),
  decimalLittleEndian(label: 'Onluk — Ters Bayt (10H / RFID)', shortLabel: '10H Ters'),
  decimalBigEndian(label: 'Onluk — Düz Bayt (MSB)', shortLabel: 'Onluk Düz');

  const NfcUidFormat({required this.label, required this.shortLabel});

  final String label;
  final String shortLabel;
}

/// Cihazın NFC donanım ve açıklık durumu.
@immutable
class NfcHardwareStatus {
  const NfcHardwareStatus({
    required this.supported,
    required this.enabled,
    this.continuous = true,
  });

  const NfcHardwareStatus.unsupported()
      : supported = false,
        enabled = false,
        continuous = false;

  final bool supported;
  final bool enabled;

  /// Android'de `enableReaderMode` sürekli okuma yapar; iOS CoreNFC her taramada sistem penceresi açar.
  final bool continuous;
}

/// Tek bir NFC kart okuma kaydı ve tüm UID biçimleri.
@immutable
class NfcCardReading {
  const NfcCardReading({
    required this.id,
    required this.uidBytes,
    required this.cardType,
    required this.readAt,
    this.techList = const <String>[],
    this.atqa,
    this.sak,
    this.maxTransceiveLength,
    this.ndefRecords = const <String>[],
    this.note = '',
  });

  final String id;
  final List<int> uidBytes;
  final String cardType;
  final DateTime readAt;
  final List<String> techList;
  final String? atqa;
  final String? sak;
  final int? maxTransceiveLength;
  final List<String> ndefRecords;
  final String note;

  int get byteLength => uidBytes.length;

  /// Örn: `04:A3:2B:1C`
  String get hexColon => uidBytes
      .map((b) => (b & 0xFF).toRadixString(16).toUpperCase().padLeft(2, '0'))
      .join(':');

  /// Örn: `04A32B1C`
  String get hexPlain => uidBytes
      .map((b) => (b & 0xFF).toRadixString(16).toUpperCase().padLeft(2, '0'))
      .join();

  /// Örn: `1C2BA304` (Little-Endian / ters bayt sırası)
  String get hexReversed => uidBytes.reversed
      .map((b) => (b & 0xFF).toRadixString(16).toUpperCase().padLeft(2, '0'))
      .join();

  /// Örn: `1C:2B:A3:04`
  String get hexReversedColon => uidBytes.reversed
      .map((b) => (b & 0xFF).toRadixString(16).toUpperCase().padLeft(2, '0'))
      .join(':');

  /// Düz bayt (Big-Endian / MSB) işaretsiz onluk sayı.
  BigInt get decimalBigEndianValue => _bytesToBigInt(uidBytes);

  /// Ters bayt (Little-Endian / LSB) işaretsiz onluk sayı.
  /// Çoğu 13.56 MHz MIFARE / Timmy / SC500D okuyucunun 8H10D çıktısıyla uyumludur.
  BigInt get decimalLittleEndianValue => _bytesToBigInt(uidBytes.reversed);

  /// 4 baytlı kartlarda 10 hane sıfır dolgulu, diğerlerinde tam onluk değer (MSB).
  String get decimalBigEndian {
    if (uidBytes.isEmpty) return '';
    final raw = decimalBigEndianValue.toString();
    return uidBytes.length == 4 ? raw.padLeft(10, '0') : raw;
  }

  /// 4 baytlı kartlarda 10 hane sıfır dolgulu (8H10D / SC500D uyumlu), diğerlerinde tam onluk değer (LSB).
  String get decimalLittleEndian {
    if (uidBytes.isEmpty) return '';
    final raw = decimalLittleEndianValue.toString();
    return uidBytes.length == 4 ? raw.padLeft(10, '0') : raw;
  }

  /// 4 baytlı kartlarda Wiegand-26 (Facility Code + Kart No) özeti; diğer uzunluklarda null.
  String? get wiegand26Summary {
    if (uidBytes.length != 4) return null;
    // Standart 24-bit Wiegand-26 çıkarımı (son 3 bayt, MSB: byte[1] = FC, byte[2..3] = Kart No)
    final fc = uidBytes[1] & 0xFF;
    final card = ((uidBytes[2] & 0xFF) << 8) | (uidBytes[3] & 0xFF);
    return 'FC ${fc.toString().padLeft(3, '0')} / ${card.toString().padLeft(5, '0')}';
  }

  String formatted(NfcUidFormat format) {
    switch (format) {
      case NfcUidFormat.hexColon:
        return hexColon;
      case NfcUidFormat.hexPlain:
        return hexPlain;
      case NfcUidFormat.hexReversed:
        return hexReversed;
      case NfcUidFormat.decimalLittleEndian:
        return decimalLittleEndian;
      case NfcUidFormat.decimalBigEndian:
        return decimalBigEndian;
    }
  }

  NfcCardReading copyWith({String? note, DateTime? readAt}) {
    return NfcCardReading(
      id: id,
      uidBytes: uidBytes,
      cardType: cardType,
      readAt: readAt ?? this.readAt,
      techList: techList,
      atqa: atqa,
      sak: sak,
      maxTransceiveLength: maxTransceiveLength,
      ndefRecords: ndefRecords,
      note: note ?? this.note,
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'id': id,
        'uidBytes': uidBytes,
        'cardType': cardType,
        'readAt': readAt.toIso8601String(),
        'techList': techList,
        'atqa': atqa,
        'sak': sak,
        'maxTransceiveLength': maxTransceiveLength,
        'ndefRecords': ndefRecords,
        'note': note,
      };

  factory NfcCardReading.fromJson(Map<String, dynamic> json) {
    final rawBytes = (json['uidBytes'] as List<dynamic>? ?? const <dynamic>[])
        .map((e) => (e as num).toInt() & 0xFF)
        .toList(growable: false);
    final rawTech = (json['techList'] as List<dynamic>? ?? const <dynamic>[])
        .map((e) => e.toString())
        .toList(growable: false);
    final rawNdef = (json['ndefRecords'] as List<dynamic>? ?? const <dynamic>[])
        .map((e) => e.toString())
        .toList(growable: false);
    return NfcCardReading(
      id: (json['id'] as String?) ?? '${DateTime.now().microsecondsSinceEpoch}',
      uidBytes: rawBytes,
      cardType: (json['cardType'] as String?) ?? 'NFC Kartı',
      readAt: DateTime.tryParse(json['readAt'] as String? ?? '') ?? DateTime.now(),
      techList: rawTech,
      atqa: json['atqa'] as String?,
      sak: json['sak'] as String?,
      maxTransceiveLength: (json['maxTransceiveLength'] as num?)?.toInt(),
      ndefRecords: rawNdef,
      note: (json['note'] as String?) ?? '',
    );
  }

  /// Yerel kanal (Android / iOS) olay haritasından okuma kaydı üretir.
  factory NfcCardReading.fromPlatformEvent(Map<dynamic, dynamic> map) {
    final rawBytes = (map['uidBytes'] as List<dynamic>? ?? const <dynamic>[])
        .map((e) => (e as num).toInt() & 0xFF)
        .toList(growable: false);
    final rawTech = (map['techList'] as List<dynamic>? ?? const <dynamic>[])
        .map((e) => e.toString())
        .where((e) => e.isNotEmpty)
        .toList(growable: false);
    final rawNdef = (map['ndefRecords'] as List<dynamic>? ?? const <dynamic>[])
        .map((e) => e.toString())
        .where((e) => e.isNotEmpty)
        .toList(growable: false);
    final tsMs = (map['timestampMs'] as num?)?.toInt();
    final readAt = tsMs != null
        ? DateTime.fromMillisecondsSinceEpoch(tsMs)
        : DateTime.now();
    return NfcCardReading(
      id: '${readAt.microsecondsSinceEpoch}_${rawBytes.join('_')}',
      uidBytes: rawBytes,
      cardType: (map['cardType'] as String?)?.trim().isNotEmpty == true
          ? (map['cardType'] as String).trim()
          : 'NFC Kartı',
      readAt: readAt,
      techList: rawTech,
      atqa: map['atqa'] as String?,
      sak: map['sak'] as String?,
      maxTransceiveLength: (map['maxTransceiveLength'] as num?)?.toInt(),
      ndefRecords: rawNdef,
    );
  }

  /// Kullanıcı tarafından girilen HEX dizgesinden (`04:A3:2B:1C`, `04 A3 2B 1C`, `04A32B1C`)
  /// manuel kart kaydı üretir; geçersizse null döner.
  static NfcCardReading? tryParseManualHex(String input, {String note = ''}) {
    final cleaned = input.replaceAll(RegExp(r'[\s:\-_,]'), '').toUpperCase();
    if (cleaned.isEmpty || cleaned.length.isOdd || cleaned.length > 20) {
      return null;
    }
    if (!RegExp(r'^[0-9A-F]+$').hasMatch(cleaned)) {
      return null;
    }
    final bytes = <int>[];
    for (var i = 0; i < cleaned.length; i += 2) {
      bytes.add(int.parse(cleaned.substring(i, i + 2), radix: 16));
    }
    final now = DateTime.now();
    return NfcCardReading(
      id: 'manual_${now.microsecondsSinceEpoch}',
      uidBytes: bytes,
      cardType: 'Manuel HEX Girişi',
      readAt: now,
      note: note.trim(),
    );
  }

  static BigInt _bytesToBigInt(Iterable<int> bytes) {
    var acc = BigInt.zero;
    for (final b in bytes) {
      acc = (acc << 8) | BigInt.from(b & 0xFF);
    }
    return acc;
  }
}

/// Pasif NFC kapı etiketi yazma sonucu (F4c).
@immutable
class NfcTagWriteResult {
  const NfcTagWriteResult({
    required this.ok,
    required this.verified,
    required this.lockedReadOnly,
    required this.message,
  });

  final bool ok;
  final bool verified;
  final bool lockedReadOnly;
  final String message;
}

/// NFC donanım köprüsü soyutlaması (test edilebilirlik için).
abstract class NfcReaderBackend {
  Future<NfcHardwareStatus> getStatus();
  Future<void> startSession();
  Future<void> stopSession();
  Future<void> openSettings();
  Stream<NfcCardReading> get tagStream;
}

/// Pasif NFC kapı etiketi yazıcı soyutlaması (F4c; mevcut [NfcReaderBackend] sözleşmesini değiştirmez).
abstract class NfcTagWriterBackend {
  Future<NfcTagWriteResult> writeDoorTag({
    required String uri,
    required String androidPackage,
    required bool lockReadOnly,
  });

  Future<void> cancelWrite();
}

/// Android (`NfcReaderBridge`) ve iOS (`CoreNFC`) platform kanalı uygulaması.
class MethodChannelNfcReaderBackend implements NfcReaderBackend, NfcTagWriterBackend {
  MethodChannelNfcReaderBackend();

  static const MethodChannel _method = MethodChannel(
    'tr.com.gudeteknoloji.siteyonetim/nfc_reader',
  );
  static const EventChannel _events = EventChannel(
    'tr.com.gudeteknoloji.siteyonetim/nfc_reader_events',
  );

  Stream<NfcCardReading>? _cachedStream;

  @override
  Future<NfcHardwareStatus> getStatus() async {
    if (kIsWeb) return const NfcHardwareStatus.unsupported();
    try {
      final raw = await _method.invokeMapMethod<dynamic, dynamic>('getStatus');
      if (raw == null) return const NfcHardwareStatus.unsupported();
      return NfcHardwareStatus(
        supported: raw['supported'] == true,
        enabled: raw['enabled'] == true,
        continuous: raw['continuous'] != false,
      );
    } on MissingPluginException {
      return const NfcHardwareStatus.unsupported();
    } on PlatformException {
      return const NfcHardwareStatus.unsupported();
    }
  }

  @override
  Future<void> startSession() async {
    await _method.invokeMethod<bool>('startSession');
  }

  @override
  Future<void> stopSession() async {
    try {
      await _method.invokeMethod<bool>('stopSession');
    } on MissingPluginException {
      // Masaüstü / Web'de yoksay.
    } on PlatformException {
      // Oturum zaten kapalı olabilir.
    }
  }

  @override
  Future<void> openSettings() async {
    try {
      await _method.invokeMethod<bool>('openSettings');
    } on MissingPluginException {
      // Desteklenmeyen platform.
    }
  }

  @override
  Stream<NfcCardReading> get tagStream {
    if (kIsWeb) return const Stream<NfcCardReading>.empty();
    return _cachedStream ??= _events
        .receiveBroadcastStream()
        .where((event) => event is Map)
        .map((event) => NfcCardReading.fromPlatformEvent(event as Map))
        .where((reading) => reading.uidBytes.isNotEmpty);
  }

  @override
  Future<NfcTagWriteResult> writeDoorTag({
    required String uri,
    required String androidPackage,
    required bool lockReadOnly,
  }) async {
    if (kIsWeb) {
      return const NfcTagWriteResult(
        ok: false,
        verified: false,
        lockedReadOnly: false,
        message: 'Web ortamında NFC etiket yazılamaz.',
      );
    }
    try {
      final raw = await _method.invokeMapMethod<dynamic, dynamic>(
        'writeNdefUri',
        <String, dynamic>{
          'uri': uri,
          'androidPackage': androidPackage,
          'lockReadOnly': lockReadOnly,
        },
      );
      if (raw == null) {
        return const NfcTagWriteResult(
          ok: false,
          verified: false,
          lockedReadOnly: false,
          message: 'Etiket yazma yanıtı alınamadı.',
        );
      }
      return NfcTagWriteResult(
        ok: raw['ok'] == true,
        verified: raw['verified'] == true,
        lockedReadOnly: raw['lockedReadOnly'] == true,
        message: (raw['message'] as String?) ?? 'İşlem tamamlandı.',
      );
    } on MissingPluginException {
      return const NfcTagWriteResult(
        ok: false,
        verified: false,
        lockedReadOnly: false,
        message: 'Bu platformda NFC etiket yazma henüz desteklenmiyor.',
      );
    } on PlatformException catch (e) {
      return NfcTagWriteResult(
        ok: false,
        verified: false,
        lockedReadOnly: false,
        message: e.message ?? 'NFC etiket yazılamadı.',
      );
    }
  }

  @override
  Future<void> cancelWrite() async {
    if (kIsWeb) return;
    try {
      await _method.invokeMethod<bool>('cancelWrite');
    } on MissingPluginException {
      // Yoksay.
    } on PlatformException {
      // Yoksay.
    }
  }
}

/// Okunan NFC kart geçmişini yerel olarak saklayan ve CSV/metin dışa aktarımı üreten servis.
class NfcCardHistoryStore {
  static const String _storageKey = 'super_user_nfc_card_history_v1';
  static const String _formatKey = 'super_user_nfc_uid_format_v1';
  static const int maxItems = 250;

  static Future<List<NfcCardReading>> load() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final raw = prefs.getString(_storageKey);
      if (raw == null || raw.trim().isEmpty) return <NfcCardReading>[];
      final decoded = jsonDecode(raw);
      if (decoded is! List) return <NfcCardReading>[];
      return decoded
          .whereType<Map<dynamic, dynamic>>()
          .map((e) => NfcCardReading.fromJson(Map<String, dynamic>.from(e)))
          .where((e) => e.uidBytes.isNotEmpty)
          .toList(growable: true);
    } catch (_) {
      return <NfcCardReading>[];
    }
  }

  static Future<void> save(List<NfcCardReading> items) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final trimmed = items.take(maxItems).map((e) => e.toJson()).toList();
      await prefs.setString(_storageKey, jsonEncode(trimmed));
    } catch (_) {
      // Depolama hatası akışı durdurmasın.
    }
  }

  static Future<NfcUidFormat> loadPreferredFormat() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final name = prefs.getString(_formatKey);
      return NfcUidFormat.values.firstWhere(
        (f) => f.name == name,
        orElse: () => NfcUidFormat.hexColon,
      );
    } catch (_) {
      return NfcUidFormat.hexColon;
    }
  }

  static Future<void> savePreferredFormat(NfcUidFormat format) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_formatKey, format.name);
    } catch (_) {}
  }

  /// Tüm okunan kartları Excel / sunucu aktarımı için CSV metnine çevirir.
  static String exportCsv(List<NfcCardReading> items) {
    String esc(String v) {
      if (v.contains(',') || v.contains('"') || v.contains('\n')) {
        return '"${v.replaceAll('"', '""')}"';
      }
      return v;
    }

    final buf = StringBuffer()
      ..writeln('Tarih,HEX,Ters_HEX,Onluk_10H_Ters,Onluk_Duz,Kart_Tipi,Bayt,Not');
    for (final item in items) {
      final dt = item.readAt.toIso8601String();
      buf.writeln([
        esc(dt),
        esc(item.hexPlain),
        esc(item.hexReversed),
        esc(item.decimalLittleEndian),
        esc(item.decimalBigEndian),
        esc(item.cardType),
        item.byteLength.toString(),
        esc(item.note),
      ].join(','));
    }
    return buf.toString();
  }
}
