import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:phosphor_glyphs/phosphor_glyphs.dart';
import 'package:share_plus/share_plus.dart';
import 'package:site_kapi_kontrol/services/nfc_card_reader_service.dart';
import 'package:site_kapi_kontrol/ui/design/app_card.dart';
import 'package:site_kapi_kontrol/ui/design/app_snack.dart';
import 'package:site_kapi_kontrol/ui/design/icon_orb.dart';
import 'package:site_kapi_kontrol/ui/design/status_chip.dart';
import 'package:site_kapi_kontrol/ui/design/tokens.dart';
import 'package:site_kapi_kontrol/ui/widgets/workspace_split_shell.dart';

/// Süper kullanıcı için NFC kart ID (UID) okuyucu ve dönüştürücü ekranı.
///
/// Android'de `NfcAdapter.enableReaderMode` ile sürekli kart tarar, iOS'ta CoreNFC oturumu açar.
/// Okunan kartın UID'sini HEX, Ters Bayt HEX, 10 Hane Onluk (SC500D / RFID uyumlu) ve Düz Onluk
/// biçimlerinde gösterir; not ekleme, geçmiş kaydı, panoya kopyalama ve CSV dışa aktarım sunar.
class NfcCardReaderView extends StatefulWidget {
  const NfcCardReaderView({
    super.key,
    this.backend,
  });

  /// Testlerde sahte NFC arka ucu geçmek için isteğe bağlıdır.
  final NfcReaderBackend? backend;

  @override
  State<NfcCardReaderView> createState() => NfcCardReaderViewState();
}

class NfcCardReaderViewState extends State<NfcCardReaderView>
    with WidgetsBindingObserver {
  late final NfcReaderBackend _backend =
      widget.backend ?? MethodChannelNfcReaderBackend();

  StreamSubscription<NfcCardReading>? _tagSub;
  final TextEditingController _searchController = TextEditingController();

  NfcHardwareStatus _status = const NfcHardwareStatus.unsupported();
  bool _loadingStatus = true;
  bool _isScanning = false;
  bool _autoCopyOnScan = true;
  NfcUidFormat _selectedFormat = NfcUidFormat.hexColon;

  NfcCardReading? _latestReading;
  List<NfcCardReading> _history = <NfcCardReading>[];
  String _searchQuery = '';
  String? _statusMessage;

  DateTime? _lastTapAt;
  String? _lastTapHex;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _searchController.addListener(() {
      if (!mounted) return;
      setState(() {
        _searchQuery = _searchController.text.trim().toLowerCase();
      });
    });
    unawaited(_initialize());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      unawaited(_refreshHardwareStatus());
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _tagSub?.cancel();
    _searchController.dispose();
    if (_isScanning) {
      unawaited(_backend.stopSession());
    }
    super.dispose();
  }

  /// AppBar yenileme düğmesi çağırır.
  Future<void> reload() async {
    await _refreshHardwareStatus();
  }

  Future<void> _initialize() async {
    final results = await Future.wait<dynamic>([
      _backend.getStatus(),
      NfcCardHistoryStore.load(),
      NfcCardHistoryStore.loadPreferredFormat(),
    ]);
    if (!mounted) return;

    final status = results[0] as NfcHardwareStatus;
    final history = results[1] as List<NfcCardReading>;
    final format = results[2] as NfcUidFormat;

    setState(() {
      _status = status;
      _history = history;
      _latestReading = history.isNotEmpty ? history.first : null;
      _selectedFormat = format;
      _loadingStatus = false;
    });

    _tagSub = _backend.tagStream.listen(
      _onTagDiscovered,
      onError: (Object error) {
        if (!mounted) return;
        setState(() {
          _isScanning = false;
          _statusMessage = 'NFC okuma hatası: $error';
        });
        AppSnack.show(
          context,
          'NFC oturumu kesildi: $error',
          kind: AppSnackKind.warning,
        );
      },
    );
  }

  Future<void> _refreshHardwareStatus() async {
    final status = await _backend.getStatus();
    if (!mounted) return;
    setState(() {
      _status = status;
      _loadingStatus = false;
      if (!status.supported || !status.enabled) {
        _isScanning = false;
      }
    });
  }

  Future<void> _toggleScanning() async {
    if (_isScanning) {
      await _stopScanning();
    } else {
      await _startScanning();
    }
  }

  Future<void> _startScanning() async {
    await _refreshHardwareStatus();
    if (!mounted) return;

    if (!_status.supported) {
      AppSnack.show(
        context,
        'Bu cihazda NFC donanımı bulunmuyor. Sağdaki "Manuel HEX" aracını kullanabilirsiniz.',
        kind: AppSnackKind.warning,
      );
      return;
    }
    if (!_status.enabled) {
      AppSnack.show(
        context,
        'NFC kapalı. Lütfen cihaz ayarlarından NFC özelliğini açın.',
        kind: AppSnackKind.warning,
      );
      return;
    }

    try {
      await _backend.startSession();
      if (!mounted) return;
      setState(() {
        _isScanning = true;
        _statusMessage = _status.continuous
            ? 'Dinleniyor: NFC kartını telefonun arkasına yaklaştırın.'
            : 'NFC kartını telefonun üst kısmına yaklaştırın.';
      });
    } on PlatformException catch (e) {
      if (!mounted) return;
      setState(() {
        _isScanning = false;
        _statusMessage = e.message ?? 'NFC okuyucu başlatılamadı.';
      });
      AppSnack.show(
        context,
        e.message ?? 'NFC okuyucu başlatılamadı.',
        kind: AppSnackKind.error,
      );
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _isScanning = false;
        _statusMessage = 'NFC okuyucu başlatılamadı: $e';
      });
      AppSnack.show(
        context,
        'NFC okuyucu başlatılamadı: $e',
        kind: AppSnackKind.error,
      );
    }
  }

  Future<void> _stopScanning() async {
    await _backend.stopSession();
    if (!mounted) return;
    setState(() {
      _isScanning = false;
      _statusMessage = null;
    });
  }

  void _onTagDiscovered(NfcCardReading reading) {
    if (!mounted) return;

    final now = DateTime.now();
    // Android'de kart anten üzerinde sabit dururken aynı UID'nin saniyede birden fazla kez
    // geçmişe düşmesini engelle (1.5 sn koruma).
    if (_lastTapHex == reading.hexPlain &&
        _lastTapAt != null &&
        now.difference(_lastTapAt!) < const Duration(milliseconds: 1500)) {
      return;
    }
    _lastTapHex = reading.hexPlain;
    _lastTapAt = now;

    unawaited(HapticFeedback.mediumImpact());

    // Geçmişte aynı kart varsa mevcut notunu koruyarak en üste taşı.
    final existingIdx = _history.indexWhere(
      (item) => item.hexPlain == reading.hexPlain,
    );
    final merged = existingIdx >= 0 && _history[existingIdx].note.isNotEmpty
        ? reading.copyWith(note: _history[existingIdx].note)
        : reading;

    final updatedHistory = <NfcCardReading>[
      merged,
      ..._history.where((item) => item.hexPlain != reading.hexPlain),
    ];

    setState(() {
      _latestReading = merged;
      _history = updatedHistory;
      if (!_status.continuous) {
        _isScanning = false;
      }
      _statusMessage = existingIdx >= 0
          ? 'Kart tekrar okundu (zaman güncellendi): ${merged.formatted(_selectedFormat)}'
          : 'Yeni kart okundu: ${merged.formatted(_selectedFormat)}';
    });

    unawaited(NfcCardHistoryStore.save(updatedHistory));

    if (_autoCopyOnScan) {
      final value = merged.formatted(_selectedFormat);
      unawaited(Clipboard.setData(ClipboardData(text: value)));
      AppSnack.show(
        context,
        'Kart okundu ve kopyalandı: $value',
        kind: AppSnackKind.success,
        replace: true,
        duration: const Duration(seconds: 2),
      );
    } else {
      AppSnack.show(
        context,
        'Kart okundu: ${merged.formatted(_selectedFormat)}',
        kind: AppSnackKind.success,
        replace: true,
        duration: const Duration(seconds: 2),
      );
    }
  }

  Future<void> _selectFormat(NfcUidFormat format) async {
    setState(() => _selectedFormat = format);
    await NfcCardHistoryStore.savePreferredFormat(format);
  }

  Future<void> _copyValue(String value, {String? label}) async {
    if (value.isEmpty) return;
    await Clipboard.setData(ClipboardData(text: value));
    unawaited(HapticFeedback.selectionClick());
    if (!mounted) return;
    AppSnack.show(
      context,
      label == null ? 'Kopyalandı: $value' : '$label kopyalandı: $value',
      kind: AppSnackKind.success,
      replace: true,
      duration: const Duration(seconds: 2),
    );
  }

  Future<void> _editNote(NfcCardReading reading) async {
    final controller = TextEditingController(text: reading.note);
    final saved = await showDialog<String>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Kart Notu / Etiketi'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'UID: ${reading.hexColon}',
              style: Theme.of(dialogContext).textTheme.bodySmall?.copyWith(
                    fontFamily: 'monospace',
                  ),
            ),
            const SizedBox(height: AppSpace.md),
            TextField(
              controller: controller,
              autofocus: true,
              textInputAction: TextInputAction.done,
              decoration: const InputDecoration(
                labelText: 'Not (örn. A Blok Daire 12 / Yedek Kart #1)',
                border: OutlineInputBorder(),
              ),
              onSubmitted: (v) => Navigator.of(dialogContext).pop(v),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(),
            child: const Text('İptal'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(controller.text),
            child: const Text('Kaydet'),
          ),
        ],
      ),
    );
    controller.dispose();
    if (saved == null || !mounted) return;

    final trimmed = saved.trim();
    final updatedList = _history
        .map(
          (item) => item.hexPlain == reading.hexPlain
              ? item.copyWith(note: trimmed)
              : item,
        )
        .toList();
    setState(() {
      _history = updatedList;
      if (_latestReading?.hexPlain == reading.hexPlain) {
        _latestReading = _latestReading!.copyWith(note: trimmed);
      }
    });
    await NfcCardHistoryStore.save(updatedList);
  }

  Future<void> _openManualHexDialog() async {
    final hexController = TextEditingController();
    final noteController = TextEditingController();
    String? errorText;

    final added = await showDialog<NfcCardReading>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Manuel HEX UID Dönüştür / Ekle'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextField(
                controller: hexController,
                autofocus: true,
                textCapitalization: TextCapitalization.characters,
                decoration: InputDecoration(
                  labelText: 'Kart HEX UID',
                  hintText: 'Örn: 04:A3:2B:1C veya 04A32B1C',
                  errorText: errorText,
                  border: const OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: AppSpace.md),
              TextField(
                controller: noteController,
                decoration: const InputDecoration(
                  labelText: 'Not / Etiket (isteğe bağlı)',
                  border: OutlineInputBorder(),
                ),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(),
              child: const Text('İptal'),
            ),
            FilledButton(
              onPressed: () {
                final parsed = NfcCardReading.tryParseManualHex(
                  hexController.text,
                  note: noteController.text,
                );
                if (parsed == null) {
                  setDialogState(() {
                    errorText =
                        'Geçerli çift haneli HEX girin (örn. 04A32B1C veya 04:A3:2B:1C).';
                  });
                  return;
                }
                Navigator.of(ctx).pop(parsed);
              },
              child: const Text('Dönüştür ve Ekle'),
            ),
          ],
        ),
      ),
    );
    hexController.dispose();
    noteController.dispose();

    if (added == null || !mounted) return;
    final updated = <NfcCardReading>[
      added,
      ..._history.where((item) => item.hexPlain != added.hexPlain),
    ];
    setState(() {
      _latestReading = added;
      _history = updated;
      _statusMessage =
          'Manuel UID dönüştürüldü: ${added.formatted(_selectedFormat)}';
    });
    await NfcCardHistoryStore.save(updated);
  }

  Future<void> _deleteItem(NfcCardReading reading) async {
    final updated = _history
        .where((item) => item.hexPlain != reading.hexPlain)
        .toList();
    setState(() {
      _history = updated;
      if (_latestReading?.hexPlain == reading.hexPlain) {
        _latestReading = updated.isNotEmpty ? updated.first : null;
      }
    });
    await NfcCardHistoryStore.save(updated);
  }

  Future<void> _clearHistory() async {
    if (_history.isEmpty) return;
    final ok = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Geçmişi Temizle'),
        content: Text(
          'Kayıtlı ${_history.length} NFC kart kaydının tamamı bu cihazdan silinsin mi?',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('İptal'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('Temizle'),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() {
      _history = <NfcCardReading>[];
      _latestReading = null;
      _statusMessage = null;
    });
    await NfcCardHistoryStore.save(const <NfcCardReading>[]);
  }

  Future<void> _copyCsv() async {
    if (_history.isEmpty) return;
    final csv = NfcCardHistoryStore.exportCsv(_history);
    await Clipboard.setData(ClipboardData(text: csv));
    if (!mounted) return;
    AppSnack.show(
      context,
      '${_history.length} kart CSV biçiminde panoya kopyalandı.',
      kind: AppSnackKind.success,
    );
  }

  Future<void> _shareCsv() async {
    if (_history.isEmpty) return;
    final csv = NfcCardHistoryStore.exportCsv(_history);
    try {
      await SharePlus.instance.share(
        ShareParams(
          text: csv,
          subject: 'NFC Kart ID Listesi (${_history.length} kart)',
        ),
      );
    } catch (_) {
      await _copyCsv();
    }
  }

  List<NfcCardReading> get _filteredHistory {
    if (_searchQuery.isEmpty) return _history;
    return _history.where((item) {
      return item.hexPlain.toLowerCase().contains(_searchQuery) ||
          item.hexColon.toLowerCase().contains(_searchQuery) ||
          item.hexReversed.toLowerCase().contains(_searchQuery) ||
          item.decimalLittleEndian.toLowerCase().contains(_searchQuery) ||
          item.decimalBigEndian.toLowerCase().contains(_searchQuery) ||
          item.cardType.toLowerCase().contains(_searchQuery) ||
          item.note.toLowerCase().contains(_searchQuery);
    }).toList(growable: false);
  }

  String _formatTime(DateTime dt) {
    final d = dt.day.toString().padLeft(2, '0');
    final m = dt.month.toString().padLeft(2, '0');
    final h = dt.hour.toString().padLeft(2, '0');
    final min = dt.minute.toString().padLeft(2, '0');
    final s = dt.second.toString().padLeft(2, '0');
    return '$d.$m.${dt.year} $h:$min:$s';
  }

  @override
  Widget build(BuildContext context) {
    return WorkspaceSplitShell(
      leftFlex: 6,
      rightFlex: 6,
      left: _buildReaderPane(context),
      right: _buildHistoryPane(context),
    );
  }

  Widget _buildReaderPane(BuildContext context) {
    final th = Theme.of(context).textTheme;
    final p = context.palette;

    final (String chipLabel, AppTone chipTone, bool chipPulse) = _loadingStatus
        ? ('Kontrol...', AppTone.neutral, false)
        : !_status.supported
            ? ('NFC Yok', AppTone.neutral, false)
            : !_status.enabled
                ? ('Kapalı', AppTone.warning, false)
                : _isScanning
                    ? ('Taranıyor', AppTone.success, true)
                    : ('Hazır', AppTone.info, false);

    return WorkspacePaneCard(
      icon: PhosphorIconsRegular.contactlessPayment,
      title: 'NFC Kart ID Okuyucu',
      tone: AppTone.primary,
      trailing: StatusChip(
        label: chipLabel,
        tone: chipTone,
        pulse: chipPulse,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          AppCard(
            level: 2,
            padding: const EdgeInsets.all(AppSpace.lg),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Center(
                  child: IconOrb(
                    icon: PhosphorIconsRegular.contactlessPayment,
                    size: 72,
                    glow: _isScanning,
                    tone: _isScanning
                        ? AppTone.success
                        : (_status.supported && _status.enabled
                            ? AppTone.primary
                            : AppTone.neutral),
                  ),
                ),
                const SizedBox(height: AppSpace.md),
                Text(
                  _isScanning
                      ? 'NFC kartını telefonun arkasına yaklaştırın'
                      : 'Kart ID (UID) Okumaya Başla',
                  textAlign: TextAlign.center,
                  style: th.titleMedium,
                ),
                const SizedBox(height: AppSpace.xs),
                Text(
                  _statusMessage ??
                      (_status.supported
                          ? (_status.enabled
                              ? '13.56 MHz MIFARE Classic, Ultralight, DESFire ve ISO 14443/15693 kartların UID bilgisini okur.'
                              : 'Cihazınızda NFC kapalı. Okuma yapmak için NFC ayarını açın.')
                          : 'Bu cihazda NFC donanımı yok. Yine de Manuel HEX aracıyla UID format dönüştürebilirsiniz.'),
                  textAlign: TextAlign.center,
                  style: th.bodySmall?.copyWith(color: p.textMuted, height: 1.45),
                ),
                const SizedBox(height: AppSpace.lg),
                Wrap(
                  alignment: WrapAlignment.center,
                  spacing: AppSpace.sm,
                  runSpacing: AppSpace.sm,
                  children: [
                    if (_status.supported && _status.enabled)
                      FilledButton.icon(
                        key: const ValueKey<String>('nfc_scan_toggle_button'),
                        onPressed: _toggleScanning,
                        icon: Icon(
                          _isScanning
                              ? Icons.stop_circle_outlined
                              : Icons.nfc_rounded,
                        ),
                        label: Text(
                          _isScanning ? 'Okumayı Durdur' : 'NFC Okumayı Başlat',
                        ),
                      ),
                    if (_status.supported && !_status.enabled)
                      FilledButton.icon(
                        key: const ValueKey<String>('nfc_open_settings_button'),
                        onPressed: () async {
                          await _backend.openSettings();
                        },
                        icon: const Icon(Icons.settings_outlined),
                        label: const Text('NFC Ayarlarını Aç'),
                      ),
                    OutlinedButton.icon(
                      key: const ValueKey<String>('nfc_manual_hex_button'),
                      onPressed: _openManualHexDialog,
                      icon: const Icon(Icons.keyboard_alt_outlined),
                      label: const Text('Manuel HEX'),
                    ),
                  ],
                ),
                const SizedBox(height: AppSpace.md),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  dense: true,
                  value: _autoCopyOnScan,
                  onChanged: (v) => setState(() => _autoCopyOnScan = v),
                  title: Text(
                    'Okutunca seçili biçimi otomatik kopyala',
                    style: th.bodySmall?.copyWith(fontWeight: FontWeight.w600),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: AppSpace.md),
          Text(
            'Varsayılan Gösterim ve Kopyalama Biçimi',
            style: th.labelMedium?.copyWith(color: p.textMuted),
          ),
          const SizedBox(height: AppSpace.xs),
          Wrap(
            spacing: AppSpace.xs,
            runSpacing: AppSpace.xs,
            children: [
              for (final fmt in NfcUidFormat.values)
                ChoiceChip(
                  label: Text(fmt.shortLabel),
                  selected: _selectedFormat == fmt,
                  onSelected: (_) => unawaited(_selectFormat(fmt)),
                ),
            ],
          ),
          if (_latestReading != null) ...[
            const SizedBox(height: AppSpace.lg),
            _buildLatestCardDetails(context, _latestReading!),
          ],
        ],
      ),
    );
  }

  Widget _buildLatestCardDetails(BuildContext context, NfcCardReading card) {
    final th = Theme.of(context).textTheme;
    final p = context.palette;
    final primaryValue = card.formatted(_selectedFormat);

    return AppCard(
      level: 1,
      padding: const EdgeInsets.all(AppSpace.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  'Son Okunan Kart',
                  style: th.titleSmall,
                ),
              ),
              TextButton.icon(
                onPressed: () => _editNote(card),
                icon: const Icon(Icons.edit_note_rounded, size: 18),
                label: Text(card.note.isEmpty ? 'Not Ekle' : 'Notu Düzenle'),
              ),
            ],
          ),
          if (card.note.isNotEmpty) ...[
            const SizedBox(height: AppSpace.xs),
            Container(
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpace.sm,
                vertical: AppSpace.xs,
              ),
              decoration: BoxDecoration(
                color: p.surfaceMuted,
                borderRadius: BorderRadius.circular(AppRadius.sm),
              ),
              child: Text(
                card.note,
                style: th.bodySmall?.copyWith(fontWeight: FontWeight.w600),
              ),
            ),
          ],
          const SizedBox(height: AppSpace.sm),
          Container(
            padding: const EdgeInsets.all(AppSpace.md),
            decoration: BoxDecoration(
              color: p.surfaceMuted,
              borderRadius: BorderRadius.circular(AppRadius.md),
              border: Border.all(color: p.border),
            ),
            child: Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        _selectedFormat.label,
                        style: th.labelSmall?.copyWith(color: p.textMuted),
                      ),
                      const SizedBox(height: 4),
                      SelectableText(
                        primaryValue,
                        key: const ValueKey<String>('nfc_primary_uid_value'),
                        style: th.headlineSmall?.copyWith(
                          fontFamily: 'monospace',
                          fontWeight: FontWeight.w700,
                          letterSpacing: 1.1,
                        ),
                      ),
                    ],
                  ),
                ),
                IconButton.filledTonal(
                  tooltip: 'Kopyala',
                  onPressed: () => _copyValue(
                    primaryValue,
                    label: _selectedFormat.shortLabel,
                  ),
                  icon: const Icon(Icons.copy_rounded),
                ),
              ],
            ),
          ),
          const SizedBox(height: AppSpace.md),
          _UidFormatRow(
            label: 'HEX (İki Noktalı)',
            value: card.hexColon,
            onCopy: () => _copyValue(card.hexColon, label: 'HEX'),
          ),
          _UidFormatRow(
            label: 'HEX (Düz)',
            value: card.hexPlain,
            onCopy: () => _copyValue(card.hexPlain, label: 'Düz HEX'),
          ),
          _UidFormatRow(
            label: 'Ters Bayt HEX (LSB)',
            value: card.hexReversed,
            onCopy: () => _copyValue(card.hexReversed, label: 'Ters HEX'),
          ),
          _UidFormatRow(
            label: 'Onluk — Ters Bayt (10H / SC500D-RFID)',
            value: card.decimalLittleEndian,
            onCopy: () => _copyValue(
              card.decimalLittleEndian,
              label: '10H Ters Onluk',
            ),
          ),
          _UidFormatRow(
            label: 'Onluk — Düz Bayt (MSB)',
            value: card.decimalBigEndian,
            onCopy: () => _copyValue(
              card.decimalBigEndian,
              label: 'Düz Onluk',
            ),
          ),
          if (card.wiegand26Summary != null)
            _UidFormatRow(
              label: 'Wiegand-26 (Son 3 Bayt)',
              value: card.wiegand26Summary!,
              onCopy: () => _copyValue(
                card.wiegand26Summary!,
                label: 'Wiegand-26',
              ),
            ),
          const Divider(height: AppSpace.lg),
          Wrap(
            spacing: AppSpace.xs,
            runSpacing: AppSpace.xs,
            children: [
              _TechPill(label: card.cardType),
              _TechPill(label: '${card.byteLength} Bayt (${card.byteLength * 8}-bit)'),
              if (card.atqa != null) _TechPill(label: 'ATQA ${card.atqa}'),
              if (card.sak != null) _TechPill(label: 'SAK ${card.sak}'),
              for (final tech in card.techList) _TechPill(label: tech),
            ],
          ),
          if (card.ndefRecords.isNotEmpty) ...[
            const SizedBox(height: AppSpace.sm),
            Text(
              'NDEF İçeriği:',
              style: th.labelSmall?.copyWith(color: p.textMuted),
            ),
            const SizedBox(height: 4),
            for (final rec in card.ndefRecords)
              SelectableText(
                rec,
                style: th.bodySmall?.copyWith(fontFamily: 'monospace'),
              ),
          ],
          const SizedBox(height: AppSpace.xs),
          Text(
            'Okuma zamanı: ${_formatTime(card.readAt)}',
            style: th.labelSmall?.copyWith(color: p.textMuted),
          ),
        ],
      ),
    );
  }

  Widget _buildHistoryPane(BuildContext context) {
    final th = Theme.of(context).textTheme;
    final p = context.palette;
    final items = _filteredHistory;

    return WorkspacePaneCard(
      icon: Icons.history_rounded,
      title: 'Okunan Kartlar (${_history.length})',
      tone: AppTone.info,
      trailing: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          IconButton(
            tooltip: 'CSV Kopyala',
            visualDensity: VisualDensity.compact,
            constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
            padding: EdgeInsets.zero,
            onPressed: _history.isEmpty ? null : _copyCsv,
            icon: const Icon(Icons.copy_all_rounded, size: 19),
          ),
          IconButton(
            tooltip: 'Listeyi Paylaş',
            visualDensity: VisualDensity.compact,
            constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
            padding: EdgeInsets.zero,
            onPressed: _history.isEmpty ? null : _shareCsv,
            icon: const Icon(Icons.share_outlined, size: 19),
          ),
          IconButton(
            tooltip: 'Geçmişi Temizle',
            visualDensity: VisualDensity.compact,
            constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
            padding: EdgeInsets.zero,
            onPressed: _history.isEmpty ? null : _clearHistory,
            icon: const Icon(Icons.delete_sweep_outlined, size: 19),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (_history.isNotEmpty) ...[
            TextField(
              controller: _searchController,
              decoration: InputDecoration(
                isDense: true,
                prefixIcon: const Icon(Icons.search_rounded, size: 20),
                hintText: 'UID, onluk numara veya not ara...',
                border: const OutlineInputBorder(),
                suffixIcon: _searchQuery.isEmpty
                    ? null
                    : IconButton(
                        tooltip: 'Aramayı temizle',
                        onPressed: _searchController.clear,
                        icon: const Icon(Icons.close_rounded, size: 18),
                      ),
              ),
            ),
            const SizedBox(height: AppSpace.md),
          ],
          if (_history.isEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: AppSpace.xl),
              child: Column(
                children: [
                  Icon(
                    PhosphorIconsRegular.contactlessPayment,
                    size: 42,
                    color: p.textMuted,
                  ),
                  const SizedBox(height: AppSpace.sm),
                  Text(
                    'Henüz okunan NFC kart yok',
                    style: th.titleSmall,
                    textAlign: TextAlign.center,
                  ),
                  const SizedBox(height: AppSpace.xs),
                  Text(
                    'Okumayı başlatıp kartlarınızı telefonun arkasına yaklaştırın; okunan kartlar otomatik olarak burada saklanır.',
                    style: th.bodySmall?.copyWith(color: p.textMuted),
                    textAlign: TextAlign.center,
                  ),
                ],
              ),
            )
          else if (items.isEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: AppSpace.lg),
              child: Text(
                'Aramanızla eşleşen kart kaydı bulunamadı.',
                style: th.bodySmall?.copyWith(color: p.textMuted),
                textAlign: TextAlign.center,
              ),
            )
          else
            ListView.separated(
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              itemCount: items.length,
              separatorBuilder: (_, _) => const SizedBox(height: AppSpace.xs),
              itemBuilder: (context, index) {
                final item = items[index];
                final selected = _latestReading?.hexPlain == item.hexPlain;
                final formatted = item.formatted(_selectedFormat);
                return InkWell(
                  borderRadius: BorderRadius.circular(AppRadius.md),
                  onTap: () => setState(() => _latestReading = item),
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpace.md,
                      vertical: AppSpace.sm,
                    ),
                    decoration: BoxDecoration(
                      color: selected ? p.surfaceMuted : p.surface,
                      borderRadius: BorderRadius.circular(AppRadius.md),
                      border: Border.all(
                        color: selected ? AppTone.primary.ink(p) : p.border,
                      ),
                    ),
                    child: Row(
                      children: [
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                formatted,
                                style: th.titleSmall?.copyWith(
                                  fontFamily: 'monospace',
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                              const SizedBox(height: 2),
                              Text(
                                item.note.isNotEmpty
                                    ? '${item.note} • ${item.cardType}'
                                    : '${item.cardType} • ${item.byteLength}B',
                                style: th.bodySmall?.copyWith(
                                  color: p.textMuted,
                                ),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                              Text(
                                _formatTime(item.readAt),
                                style: th.labelSmall?.copyWith(
                                  color: p.textMuted,
                                ),
                              ),
                            ],
                          ),
                        ),
                        IconButton(
                          tooltip: 'Kopyala',
                          onPressed: () => _copyValue(
                            formatted,
                            label: _selectedFormat.shortLabel,
                          ),
                          icon: const Icon(Icons.copy_rounded, size: 18),
                        ),
                        IconButton(
                          tooltip: 'Not düzenle',
                          onPressed: () => _editNote(item),
                          icon: const Icon(Icons.edit_note_rounded, size: 18),
                        ),
                        IconButton(
                          tooltip: 'Sil',
                          onPressed: () => _deleteItem(item),
                          icon: const Icon(Icons.close_rounded, size: 18),
                        ),
                      ],
                    ),
                  ),
                );
              },
            ),
        ],
      ),
    );
  }
}

class _UidFormatRow extends StatelessWidget {
  const _UidFormatRow({
    required this.label,
    required this.value,
    required this.onCopy,
  });

  final String label;
  final String value;
  final VoidCallback onCopy;

  @override
  Widget build(BuildContext context) {
    final th = Theme.of(context).textTheme;
    final p = context.palette;

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  label,
                  style: th.labelSmall?.copyWith(color: p.textMuted),
                ),
                SelectableText(
                  value,
                  style: th.bodyMedium?.copyWith(
                    fontFamily: 'monospace',
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
          ),
          IconButton(
            tooltip: '$label kopyala',
            visualDensity: VisualDensity.compact,
            onPressed: onCopy,
            icon: const Icon(Icons.copy_rounded, size: 18),
          ),
        ],
      ),
    );
  }
}

class _TechPill extends StatelessWidget {
  const _TechPill({required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final th = Theme.of(context).textTheme;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: p.surfaceMuted,
        borderRadius: BorderRadius.circular(AppRadius.sm),
        border: Border.all(color: p.border),
      ),
      child: Text(
        label,
        style: th.labelSmall?.copyWith(color: p.textMuted),
      ),
    );
  }
}
