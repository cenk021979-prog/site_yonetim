import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:site_kapi_kontrol/models/user_role.dart';
import 'package:site_kapi_kontrol/services/nfc_card_reader_service.dart';
import 'package:site_kapi_kontrol/styles/app_theme.dart';
import 'package:site_kapi_kontrol/ui/views/nfc_card_reader_view.dart';
import 'package:site_kapi_kontrol/ui/widgets/yan_menu.dart';

class _FakeNfcBackend implements NfcReaderBackend {
  _FakeNfcBackend({required this.status});

  NfcHardwareStatus status;
  bool started = false;
  bool stopped = false;
  bool openedSettings = false;
  final StreamController<NfcCardReading> controller =
      StreamController<NfcCardReading>.broadcast();

  @override
  Future<NfcHardwareStatus> getStatus() async => status;

  @override
  Future<void> startSession() async {
    started = true;
  }

  @override
  Future<void> stopSession() async {
    stopped = true;
  }

  @override
  Future<void> openSettings() async {
    openedSettings = true;
  }

  @override
  Stream<NfcCardReading> get tagStream => controller.stream;

  void emitTag(NfcCardReading reading) => controller.add(reading);

  Future<void> dispose() => controller.close();
}

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues(<String, Object>{});
  });

  group('NfcCardReading UID dönüştürme', () {
    test('4 bayt MIFARE UID tüm biçimlere doğru çevrilir', () {
      final card = NfcCardReading(
        id: '1',
        uidBytes: const <int>[0x04, 0xA3, 0x2B, 0x1C],
        cardType: 'MIFARE Classic 1K',
        readAt: DateTime(2026, 12, 30, 14, 30, 0),
        techList: const <String>['NfcA', 'MifareClassic'],
        atqa: '04:00',
        sak: '0x08',
      );

      expect(card.hexColon, '04:A3:2B:1C');
      expect(card.hexPlain, '04A32B1C');
      expect(card.hexReversed, '1C2BA304');
      expect(card.hexReversedColon, '1C:2B:A3:04');
      // 0x04A32B1C = 77802268
      expect(card.decimalBigEndian, '0077802268');
      // 0x1C2BA304 = 472621828
      expect(card.decimalLittleEndian, '0472621828');
      // FC = 0xA3 = 163, Card = 0x2B1C = 11036
      expect(card.wiegand26Summary, 'FC 163 / 11036');
    });

    test('7 bayt NTAG / Ultralight UID big-int ile taşmadan çevrilir', () {
      final card = NfcCardReading(
        id: '2',
        uidBytes: const <int>[0x04, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66],
        cardType: 'MIFARE Ultralight',
        readAt: DateTime(2026, 12, 30),
      );

      expect(card.byteLength, 7);
      expect(card.hexPlain, '04112233445566');
      expect(card.hexReversed, '66554433221104');
      expect(card.decimalBigEndianValue, BigInt.parse('04112233445566', radix: 16));
      expect(card.decimalLittleEndianValue, BigInt.parse('66554433221104', radix: 16));
      expect(card.wiegand26Summary, isNull);
    });

    test('manuel HEX ayrıştırma ve CSV dışa aktarım', () {
      final parsed = NfcCardReading.tryParseManualHex(
        '04:a3 2b-1c',
        note: 'A Blok 12',
      );
      expect(parsed, isNotNull);
      expect(parsed!.hexPlain, '04A32B1C');
      expect(parsed.note, 'A Blok 12');

      expect(NfcCardReading.tryParseManualHex('123'), isNull);
      expect(NfcCardReading.tryParseManualHex('ZZZZ'), isNull);
      expect(NfcCardReading.tryParseManualHex(''), isNull);

      final csv = NfcCardHistoryStore.exportCsv(<NfcCardReading>[parsed]);
      expect(csv, contains('HEX,Ters_HEX,Onluk_10H_Ters'));
      expect(csv, contains('04A32B1C,1C2BA304,0472621828,0077802268'));
      expect(csv, contains('A Blok 12'));
    });
  });

  group('Yetki: NFC Kart Okuyucu yalnızca süper kullanıcı menüsünde', () {
    test('sadece UserRole.superUser menü listesinde görünür', () {
      expect(
        YanMenu.visibleItems(role: UserRole.superUser),
        contains(SirketMenuItem.nfcKartOkuyucu),
      );
      expect(
        YanMenu.visibleItems(role: UserRole.siteManager),
        isNot(contains(SirketMenuItem.nfcKartOkuyucu)),
      );
      expect(
        YanMenu.visibleItems(role: UserRole.siteManager, isResidentMode: true),
        isNot(contains(SirketMenuItem.nfcKartOkuyucu)),
      );
      expect(
        YanMenu.visibleItems(role: UserRole.apartmentOwner),
        isNot(contains(SirketMenuItem.nfcKartOkuyucu)),
      );
      expect(
        YanMenu.visibleItems(role: UserRole.individual),
        isNot(contains(SirketMenuItem.nfcKartOkuyucu)),
      );
      expect(
        YanMenu.visibleItems(
          role: UserRole.apartmentOwner,
          canToggleMode: true,
          isResidentMode: false,
        ),
        isNot(contains(SirketMenuItem.nfcKartOkuyucu)),
      );
    });
  });

  group('NfcCardReaderView widget', () {
    testWidgets('tarama başlatır, kart okur ve tüm UID biçimlerini gösterir', (tester) async {
      final backend = _FakeNfcBackend(
        status: const NfcHardwareStatus(supported: true, enabled: true),
      );
      addTearDown(backend.dispose);

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(),
          home: Scaffold(
            body: SingleChildScrollView(
              child: NfcCardReaderView(backend: backend),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('NFC Kart ID Okuyucu'), findsOneWidget);
      expect(find.text('NFC Okumayı Başlat'), findsOneWidget);

      await tester.tap(find.byKey(const ValueKey<String>('nfc_scan_toggle_button')));
      await tester.pump();
      expect(backend.started, isTrue);
      expect(find.text('Okumayı Durdur'), findsOneWidget);

      backend.emitTag(
        NfcCardReading(
          id: 'tag-1',
          uidBytes: const <int>[0x04, 0xA3, 0x2B, 0x1C],
          cardType: 'MIFARE Classic 1K',
          readAt: DateTime(2026, 12, 30, 14, 35, 10),
          techList: const <String>['NfcA', 'MifareClassic'],
          atqa: '04:00',
          sak: '0x08',
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 200));

      expect(find.text('04:A3:2B:1C'), findsWidgets);
      expect(find.text('04A32B1C'), findsOneWidget);
      expect(find.text('1C2BA304'), findsOneWidget);
      expect(find.text('0472621828'), findsOneWidget);
      expect(find.text('MIFARE Classic 1K'), findsWidgets);
      expect(find.text('Okunan Kartlar (1)'), findsOneWidget);

      await tester.tap(find.byKey(const ValueKey<String>('nfc_scan_toggle_button')));
      await tester.pump();
      expect(backend.stopped, isTrue);
    });

    testWidgets('NFC kapalıysa Ayarları Aç düğmesi gösterilir', (tester) async {
      final backend = _FakeNfcBackend(
        status: const NfcHardwareStatus(supported: true, enabled: false),
      );
      addTearDown(backend.dispose);

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(),
          home: Scaffold(
            body: SingleChildScrollView(
              child: NfcCardReaderView(backend: backend),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('NFC Ayarlarını Aç'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey<String>('nfc_open_settings_button')));
      await tester.pump();
      expect(backend.openedSettings, isTrue);
    });

    testWidgets('320x640 dar ekranda taşma olmadan çizilir', (tester) async {
      tester.view.physicalSize = const Size(320, 640);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);

      final backend = _FakeNfcBackend(
        status: const NfcHardwareStatus(supported: true, enabled: true),
      );
      addTearDown(backend.dispose);

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(),
          home: Scaffold(
            body: SingleChildScrollView(
              child: NfcCardReaderView(backend: backend),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const ValueKey<String>('nfc_scan_toggle_button')));
      await tester.pump();
      backend.emitTag(
        NfcCardReading(
          id: 'tag-narrow',
          uidBytes: const <int>[0x04, 0xA3, 0x2B, 0x1C],
          cardType: 'MIFARE Classic 1K',
          readAt: DateTime(2026, 12, 30, 14, 40, 0),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 200));

      expect(tester.takeException(), isNull);
      expect(find.text('04:A3:2B:1C'), findsWidgets);
    });
  });
}
