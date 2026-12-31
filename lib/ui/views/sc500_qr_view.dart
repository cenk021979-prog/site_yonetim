import 'dart:async';

import 'package:flutter/material.dart';
import 'package:qr_flutter/qr_flutter.dart';
import 'package:site_kapi_kontrol/services/sc500_qr_service.dart';

/// SC500D çevrimdışı (30 sn'de bir yenilenen, kişiye özel GQ1) QR ekranı.
/// Mevcut GM60 QR ekranından tamamen bağımsızdır.
class Sc500QrView extends StatefulWidget {
  const Sc500QrView({
    super.key,
    required this.credential,
    this.doorName,
    this.onRefresh,
  });

  final Sc500QrCredential credential;
  final String? doorName;
  final Future<Sc500QrCredential?> Function()? onRefresh;

  @override
  State<Sc500QrView> createState() => _Sc500QrViewState();
}

class _Sc500QrViewState extends State<Sc500QrView> {
  late Sc500QrCredential _cred;
  Timer? _ticker;
  Sc500GeneratedQr? _currentQr;
  bool _refreshing = false;
  bool _revoked = false;

  @override
  void initState() {
    super.initState();
    _cred = widget.credential;
    _updateQr();
    _ticker = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) _updateQr();
    });
  }

  @override
  void didUpdateWidget(covariant Sc500QrView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.credential != widget.credential) {
      _cred = widget.credential;
      _updateQr();
    }
  }

  @override
  void dispose() {
    _ticker?.cancel();
    super.dispose();
  }

  void _updateQr() {
    setState(() {
      _currentQr = generateGq1Qr(
        secret: _cred.secret,
        siteCode: _cred.siteCode,
        enrollid: _cred.enrollid,
        periodSeconds: _cred.step,
      );
    });
  }

  Future<void> _handleRefresh() async {
    final callback = widget.onRefresh;
    if (callback == null || _refreshing) {
      _updateQr();
      return;
    }
    setState(() => _refreshing = true);
    try {
      final updated = await callback();
      if (!mounted) return;
      if (updated != null) {
        _cred = updated;
        _revoked = false;
      } else {
        _revoked = true;
      }
      _updateQr();
    } finally {
      if (mounted) setState(() => _refreshing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final qr = _currentQr;
    final theme = Theme.of(context);
    final now = DateTime.now();
    final expired = _cred.isExpiredAt(now);
    final notYetValid = _cred.isNotYetValidAt(now);
    final blocked = _revoked || expired || notYetValid;
    final period = (qr?.periodSeconds ?? 30).toDouble();
    final remaining = qr?.remainingSeconds ?? 0;
    final progress = (remaining / period).clamp(0.0, 1.0);
    final titleText = widget.doorName ?? _cred.siteName;

    return Scaffold(
      appBar: AppBar(
        title: Text(
          titleText,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        actions: [
          IconButton(
            tooltip: 'Yenile',
            onPressed: _refreshing ? null : _handleRefresh,
            icon: _refreshing
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.refresh),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _handleRefresh,
        child: LayoutBuilder(
          builder: (context, constraints) {
            final maxQrSize = (constraints.maxWidth - 80).clamp(180.0, 260.0);
            return SingleChildScrollView(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.all(20),
              child: ConstrainedBox(
                constraints: BoxConstraints(minHeight: constraints.maxHeight - 40),
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    if (blocked) ...[
                      Icon(
                        expired ? Icons.event_busy_rounded : Icons.schedule_rounded,
                        size: 64,
                        color: theme.colorScheme.error,
                      ),
                      const SizedBox(height: 16),
                      Text(
                        _revoked
                            ? 'Bu kapı için QR geçiş yetkiniz kaldırıldı veya bulunamadı.'
                            : (expired
                                ? 'QR geçiş yetkinizin süresi dolmuş.'
                                : 'QR geçiş yetkiniz henüz başlamadı.'),
                        textAlign: TextAlign.center,
                        style: theme.textTheme.titleMedium,
                      ),
                      const SizedBox(height: 16),
                      FilledButton.icon(
                        onPressed: _refreshing ? null : _handleRefresh,
                        icon: const Icon(Icons.refresh),
                        label: const Text('Yenile'),
                      ),
                    ] else ...[
                      Container(
                        padding: const EdgeInsets.all(16),
                        decoration: BoxDecoration(
                          color: Colors.white,
                          borderRadius: BorderRadius.circular(16),
                          border: Border.all(color: Colors.black12),
                        ),
                        child: qr == null
                            ? SizedBox(width: maxQrSize, height: maxQrSize)
                            : QrImageView(
                                data: qr.qr,
                                version: QrVersions.auto,
                                size: maxQrSize,
                                backgroundColor: Colors.white,
                                gapless: true,
                              ),
                      ),
                      const SizedBox(height: 16),
                      LinearProgressIndicator(
                        value: progress,
                        minHeight: 6,
                        borderRadius: BorderRadius.circular(3),
                      ),
                      const SizedBox(height: 10),
                      Row(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          const Icon(Icons.timer_outlined, size: 18),
                          const SizedBox(width: 6),
                          Flexible(
                            child: Text(
                              '$remaining sn sonra yenilenecek',
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: theme.textTheme.titleMedium,
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 16),
                      Container(
                        width: double.infinity,
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: theme.colorScheme.surfaceContainerHighest,
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: Row(
                          children: [
                            Icon(
                              Icons.shield_outlined,
                              size: 20,
                              color: theme.colorScheme.primary,
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Text(
                                'Bu kod internetsiz çalışır, kişiye özeldir ve tek kullanımlıktır. Ekran görüntüsü paylaşmayın.',
                                style: theme.textTheme.bodySmall,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                    const SizedBox(height: 12),
                    Text(
                      '${_cred.siteName} · #${_cred.enrollid}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall,
                    ),
                  ],
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}
