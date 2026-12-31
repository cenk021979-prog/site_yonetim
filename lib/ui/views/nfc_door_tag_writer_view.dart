import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:site_kapi_kontrol/models/door_record.dart';
import 'package:site_kapi_kontrol/models/user_role.dart';
import 'package:site_kapi_kontrol/services/nfc_card_reader_service.dart';
import 'package:site_kapi_kontrol/services/nfc_door_tag_service.dart';

/// Yönetici / Süper Kullanıcı için pasif NFC kapı etiketi (`NTAG213` / `NTAG215`)
/// yazma, doğrulama ve isteğe bağlı kalıcı salt-okunur kilitleme ekranı (F4c / K9).
class NfcDoorTagWriterView extends StatefulWidget {
  const NfcDoorTagWriterView({
    super.key,
    required this.userRole,
    required this.doors,
    this.backend,
  });

  final UserRole userRole;
  final List<DoorRecord> doors;
  final NfcTagWriterBackend? backend;

  @override
  State<NfcDoorTagWriterView> createState() => _NfcDoorTagWriterViewState();
}

class _NfcDoorTagWriterViewState extends State<NfcDoorTagWriterView> {
  late final NfcTagWriterBackend _backend;
  DoorRecord? _selectedDoor;
  bool _lockReadOnly = true;
  bool _writing = false;
  String? _statusMessage;
  bool? _lastOk;

  bool get _authorized =>
      widget.userRole == UserRole.superUser ||
      widget.userRole == UserRole.siteManager;

  @override
  void initState() {
    super.initState();
    _backend = widget.backend ?? MethodChannelNfcReaderBackend();
    if (widget.doors.isNotEmpty) {
      _selectedDoor = widget.doors.first;
    }
  }

  @override
  void dispose() {
    if (_writing) {
      _backend.cancelWrite();
    }
    super.dispose();
  }

  String _previewUri(DoorRecord door) {
    final payload = NfcDoorTagPayload(
      siteCode: door.siteCode,
      doorId: door.id,
      localUid: door.effectiveDeviceUid,
    );
    return payload.buildUri().toString();
  }

  Future<bool> _confirmPermanentLock() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Kalıcı Kilit Onayı'),
        content: const Text(
          'Etiket yazıldıktan ve doğrulandıktan sonra kalıcı olarak salt-okunur kilitlenecektir. '
          'Bu işlem geri alınamaz. Devam etmek istiyor musunuz?',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Vazgeç'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Onayla ve Yaz'),
          ),
        ],
      ),
    );
    return confirmed == true;
  }

  Future<void> _startWrite() async {
    final door = _selectedDoor;
    if (door == null || _writing) return;

    if (_lockReadOnly && !await _confirmPermanentLock()) {
      return;
    }
    if (!mounted) return;

    final uri = _previewUri(door);
    setState(() {
      _writing = true;
      _statusMessage = 'Lütfen boş NTAG213/215 etiketi telefonun NFC alanına yaklaştırın...';
      _lastOk = null;
    });

    try {
      final result = await _backend.writeDoorTag(
        uri: uri,
        androidPackage: NfcDoorTagPayload.androidPackageName,
        lockReadOnly: _lockReadOnly,
      );
      if (!mounted) return;
      if (result.ok) {
        HapticFeedback.mediumImpact();
      }
      setState(() {
        _writing = false;
        _lastOk = result.ok;
        _statusMessage = result.message;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _writing = false;
        _lastOk = false;
        _statusMessage = 'Etiket yazılırken beklenmeyen bir hata oluştu.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!_authorized) {
      return Scaffold(
        appBar: AppBar(title: const Text('Kapı NFC Etiketi Yaz')),
        body: const Center(
          child: Padding(
            padding: EdgeInsets.all(24),
            child: Text(
              'Bu araç yalnızca Site Yöneticisi veya Süper Kullanıcı yetkisiyle kullanılabilir.',
              textAlign: TextAlign.center,
            ),
          ),
        ),
      );
    }

    final door = _selectedDoor;
    final theme = Theme.of(context);

    return Scaffold(
      appBar: AppBar(
        title: const Text('Kapı NFC Etiketi Yaz'),
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(Icons.info_outline, color: theme.colorScheme.primary),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      'Metal kapı kasalarında Anti-Metal NTAG213/215 etiket kullanın. '
                      'RF çakışmasını önlemek için SC500D okuyucu bobininden en az 5–8 cm uzağa monte edin. '
                      'Etiket hiçbir şifre veya anahtar içermez.',
                      style: theme.textTheme.bodySmall,
                    ),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),
          if (widget.doors.isEmpty)
            const Text('Kayıtlı kapı bulunamadı.')
          else ...[
            DropdownButtonFormField<DoorRecord>(
              initialValue: door,
              isExpanded: true,
              decoration: const InputDecoration(
                labelText: 'Hedef Kapı',
                border: OutlineInputBorder(),
              ),
              items: widget.doors
                  .map(
                    (d) => DropdownMenuItem<DoorRecord>(
                      value: d,
                      child: Text(
                        '${d.siteName ?? "Site #${d.siteCode}"} — ${d.doorName}',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  )
                  .toList(),
              onChanged: _writing
                  ? null
                  : (value) => setState(() => _selectedDoor = value),
            ),
            const SizedBox(height: 12),
            if (door != null)
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: theme.colorScheme.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('Yazılacak NDEF URI', style: theme.textTheme.labelMedium),
                    const SizedBox(height: 4),
                    SelectableText(
                      _previewUri(door),
                      style: theme.textTheme.bodySmall,
                    ),
                  ],
                ),
              ),
            const SizedBox(height: 8),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Doğrulama sonrası kalıcı kilitle'),
              subtitle: const Text('Önerilir: sahte üzerine yazmayı engeller (geri alınamaz).'),
              value: _lockReadOnly,
              onChanged: _writing
                  ? null
                  : (v) => setState(() => _lockReadOnly = v),
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: FilledButton.icon(
                    onPressed: _writing || door == null ? null : _startWrite,
                    icon: _writing
                        ? const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.nfc),
                    label: Text(_writing ? 'Etiket bekleniyor...' : 'Etikete Yaz & Doğrula'),
                  ),
                ),
                if (_writing) ...[
                  const SizedBox(width: 8),
                  OutlinedButton(
                    onPressed: () => _backend.cancelWrite(),
                    child: const Text('İptal'),
                  ),
                ],
              ],
            ),
          ],
          if (_statusMessage != null) ...[
            const SizedBox(height: 16),
            Card(
              color: _lastOk == true
                  ? Colors.green.withValues(alpha: 0.12)
                  : _lastOk == false
                      ? Colors.red.withValues(alpha: 0.12)
                      : null,
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Text(_statusMessage!),
              ),
            ),
          ],
        ],
      ),
    );
  }
}
