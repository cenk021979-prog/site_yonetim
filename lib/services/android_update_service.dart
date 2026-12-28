import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';
import 'package:site_kapi_kontrol/config/app_config.dart';
import 'package:site_kapi_kontrol/ui/design/app_card.dart';
import 'package:site_kapi_kontrol/ui/design/app_dialog.dart';
import 'package:site_kapi_kontrol/ui/design/tokens.dart';
import 'package:url_launcher/url_launcher.dart';

/// Güncelleme APK bağlantısı yalnız `https://` ve boş olmayan host kabul eder.
bool isValidApkUpdateUrl(String? raw) {
  final text = raw?.trim();
  if (text == null || text.isEmpty) return false;
  final uri = Uri.tryParse(text);
  return uri != null &&
      uri.scheme.toLowerCase() == 'https' &&
      uri.host.isNotEmpty;
}

/// Beklenen SHA-256 (64 hex) verildiğinde indirilen özetle büyük/küçük harf duyarsız karşılaştırır.
/// Beklenen özet boş/geçersizse doğrulama engellemez (`true` döner).
bool verifySha256Hex({required String actualHex, String? expectedHex}) {
  final expected = expectedHex?.trim().toLowerCase() ?? '';
  if (expected.isEmpty || !RegExp(r'^[0-9a-f]{64}$').hasMatch(expected)) {
    return true;
  }
  return actualHex.trim().toLowerCase() == expected;
}

class _DigestCollector implements Sink<Digest> {
  Digest? value;

  @override
  void add(Digest data) => value = data;

  @override
  void close() {}
}

enum _UpdatePhase { downloading, verifying, needsPermission, error }

/// Mağazasız Android cihazlar için doğrudan uygulama içi APK indirme, SHA-256 doğrulama ve kurulum servisi.
class AndroidUpdateService {
  AndroidUpdateService._();

  static final AndroidUpdateService instance = AndroidUpdateService._();

  static const MethodChannel _installerChannel = MethodChannel(
    'tr.com.gudeteknoloji.siteyonetim/apk_installer',
  );

  bool _isBusy = false;

  bool get isSupported =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  Future<bool> _canInstallPackages() async {
    try {
      return await _installerChannel.invokeMethod<bool>('canInstallPackages') ??
          false;
    } catch (_) {
      return false;
    }
  }

  Future<void> _openPermissionSettings() async {
    try {
      await _installerChannel.invokeMethod<bool>(
        'openInstallPermissionSettings',
      );
    } catch (_) {}
  }

  Future<bool> _invokeInstall(String path) async {
    try {
      return await _installerChannel.invokeMethod<bool>('installApk', {
            'path': path,
          }) ??
          false;
    } catch (_) {
      return false;
    }
  }

  Future<String?> _fetchExpectedSha256(String targetVersion) async {
    try {
      final base = AppConfig.baseUrl.replaceAll(RegExp(r'/+$'), '');
      final res = await http
          .get(
            Uri.parse('$base/api/android/version'),
            headers: const {'Accept': 'application/json'},
          )
          .timeout(const Duration(seconds: 4));
      if (res.statusCode != 200) return null;
      final decoded = jsonDecode(utf8.decode(res.bodyBytes));
      if (decoded is! Map) return null;
      final remoteVersion = decoded['version']?.toString().trim() ?? '';
      final expectedTarget = targetVersion.trim();
      if (expectedTarget.isNotEmpty &&
          remoteVersion.isNotEmpty &&
          remoteVersion != expectedTarget) {
        return null;
      }
      final hash = decoded['sha256']?.toString().trim() ?? '';
      return RegExp(r'^[0-9a-fA-F]{64}$').hasMatch(hash) ? hash : null;
    } catch (_) {
      return null;
    }
  }

  Future<void> _openBrowserFallback(
    Uri uri,
    Future<bool> Function(Uri uri)? fallbackLauncher,
  ) async {
    try {
      if (fallbackLauncher != null) {
        await fallbackLauncher(uri);
      } else {
        await launchUrl(uri, mode: LaunchMode.externalApplication);
      }
    } catch (_) {}
  }

  /// APK dosyasını uygulama önbelleğine akışla indirir, SHA-256 doğrulaması yapar ve Android kurulum ekranını açar.
  Future<bool> downloadAndInstall(
    BuildContext context, {
    required String downloadUrl,
    required String targetVersion,
    Future<bool> Function(Uri uri)? fallbackLauncher,
  }) async {
    if (!isSupported || _isBusy || !isValidApkUpdateUrl(downloadUrl)) {
      return false;
    }
    _isBusy = true;
    final uri = Uri.parse(downloadUrl.trim());
    final phase = ValueNotifier<_UpdatePhase>(_UpdatePhase.downloading);
    final progress = ValueNotifier<double>(0.0);
    final status = ValueNotifier<String>('Güncelleme paketi hazırlanıyor...');
    final errorText = ValueNotifier<String?>(null);
    String? readyApkPath;
    var cancelled = false;
    var dialogOpen = true;
    http.Client? activeClient;

    void closeDialog(BuildContext dialogCtx) {
      if (!dialogOpen) return;
      dialogOpen = false;
      cancelled = true;
      activeClient?.close();
      if (dialogCtx.mounted) Navigator.of(dialogCtx).pop();
    }

    final dialogFuture = showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (dialogCtx) => PopScope(
        canPop: false,
        child: ValueListenableBuilder<_UpdatePhase>(
          valueListenable: phase,
          builder: (ctx, currentPhase, _) => AppDialog(
            title: currentPhase == _UpdatePhase.needsPermission
                ? 'Kurulum İzni Gerekli'
                : currentPhase == _UpdatePhase.error
                ? 'Güncelleme Başarısız'
                : 'Güncelleme İndiriliyor',
            icon: currentPhase == _UpdatePhase.error
                ? Icons.error_outline_rounded
                : Icons.system_update_rounded,
            tone: currentPhase == _UpdatePhase.error
                ? AppTone.warning
                : AppTone.primary,
            actions: [
              TextButton(
                onPressed: () {
                  unawaited(_openBrowserFallback(uri, fallbackLauncher));
                },
                child: const Text('Tarayıcı ile İndir'),
              ),
              if (currentPhase == _UpdatePhase.needsPermission) ...[
                OutlinedButton(
                  onPressed: () => unawaited(_openPermissionSettings()),
                  child: const Text('İzin Ayarını Aç'),
                ),
                FilledButton(
                  onPressed: () async {
                    final path = readyApkPath;
                    if (path == null) return;
                    if (!await _canInstallPackages()) {
                      errorText.value =
                          'İzin henüz verilmedi. Ayarlardan "Bu kaynaktan izin ver" seçeneğini açın.';
                      return;
                    }
                    final ok = await _invokeInstall(path);
                    if (ok && dialogCtx.mounted) {
                      closeDialog(dialogCtx);
                    } else {
                      errorText.value =
                          'Kurulum ekranı açılamadı. Tarayıcı ile İndir seçeneğini kullanabilirsiniz.';
                    }
                  },
                  child: const Text('Kurulumu Başlat'),
                ),
              ],
              TextButton(
                onPressed: () => closeDialog(dialogCtx),
                child: Text(
                  currentPhase == _UpdatePhase.error ? 'Kapat' : 'İptal',
                ),
              ),
            ],
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (currentPhase == _UpdatePhase.downloading ||
                      currentPhase == _UpdatePhase.verifying) ...[
                    ValueListenableBuilder<String>(
                      valueListenable: status,
                      builder: (_, text, _) => Text(
                        text,
                        style: Theme.of(ctx).textTheme.bodyMedium,
                      ),
                    ),
                    const SizedBox(height: AppSpace.md),
                    ValueListenableBuilder<double>(
                      valueListenable: progress,
                      builder: (_, value, _) => Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          LinearProgressIndicator(
                            value: value > 0 && value <= 1 ? value : null,
                          ),
                          const SizedBox(height: AppSpace.xs),
                          Text(
                            value > 0
                                ? '%${(value * 100).clamp(0, 100).toStringAsFixed(0)}'
                                : 'Bağlantı kuruluyor...',
                            style: Theme.of(ctx).textTheme.bodySmall,
                          ),
                        ],
                      ),
                    ),
                  ],
                  if (currentPhase == _UpdatePhase.needsPermission) ...[
                    Text(
                      'Kurulum için telefon ayarlarından bu kaynaktan uygulama yüklemeye izin verin, sonra geri dönüp Kurulumu Başlat\'a dokunun.',
                      style: Theme.of(ctx).textTheme.bodyMedium,
                    ),
                  ],
                  ValueListenableBuilder<String?>(
                    valueListenable: errorText,
                    builder: (_, err, _) {
                      if (err == null || err.isEmpty) {
                        return const SizedBox.shrink();
                      }
                      return Padding(
                        padding: const EdgeInsets.only(top: AppSpace.sm),
                        child: InlineNotice(
                          tone: AppTone.warning,
                          message: err,
                        ),
                      );
                    },
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );

    File? apkFile;
    IOSink? sink;
    var startedInstall = false;
    try {
      final tempDir = await getTemporaryDirectory();
      final updatesDir = Directory('${tempDir.path}/apk_updates');
      if (updatesDir.existsSync()) {
        for (final entity in updatesDir.listSync()) {
          try {
            entity.deleteSync(recursive: true);
          } catch (_) {}
        }
      } else {
        updatesDir.createSync(recursive: true);
      }
      apkFile = File('${updatesDir.path}/site_yonetim_update.apk');

      final client = http.Client();
      activeClient = client;
      final request = http.Request('GET', uri);
      final response = await client.send(request);
      if (response.statusCode != 200) {
        throw Exception('İndirme başarısız (HTTP ${response.statusCode}).');
      }

      final totalBytes = response.contentLength ?? 0;
      final outSink = apkFile.openWrite();
      sink = outSink;
      final digestSink = _DigestCollector();
      final hashSink = sha256.startChunkedConversion(digestSink);

      var downloaded = 0;
      var lastTickMs = 0;
      final sw = Stopwatch()..start();

      await for (final chunk in response.stream) {
        if (cancelled) {
          hashSink.close();
          await outSink.close();
          sink = null;
          return false;
        }
        outSink.add(chunk);
        hashSink.add(chunk);
        downloaded += chunk.length;

        final nowMs = sw.elapsedMilliseconds;
        if (totalBytes > 0 &&
            (nowMs - lastTickMs >= 100 || downloaded >= totalBytes)) {
          lastTickMs = nowMs;
          progress.value = downloaded / totalBytes;
          final mbDone = (downloaded / (1024 * 1024)).toStringAsFixed(1);
          final mbTotal = (totalBytes / (1024 * 1024)).toStringAsFixed(1);
          status.value = 'İndiriliyor: $mbDone MB / $mbTotal MB';
        }
      }
      hashSink.close();
      await outSink.flush();
      await outSink.close();
      sink = null;
      client.close();
      activeClient = null;

      if (cancelled) return false;

      phase.value = _UpdatePhase.verifying;
      status.value = 'Dosya bütünlüğü doğrulanıyor...';
      progress.value = 1.0;

      final actualHex = digestSink.value?.toString() ?? '';
      final expectedHex = await _fetchExpectedSha256(targetVersion);
      if (!verifySha256Hex(actualHex: actualHex, expectedHex: expectedHex)) {
        try {
          if (apkFile.existsSync()) apkFile.deleteSync();
        } catch (_) {}
        throw Exception(
          'İndirilen dosya bütünlük kontrolünden (SHA-256) geçemedi.',
        );
      }

      readyApkPath = apkFile.path;
      final allowed = await _canInstallPackages();
      if (!allowed) {
        phase.value = _UpdatePhase.needsPermission;
        await dialogFuture;
        return false;
      }

      startedInstall = await _invokeInstall(readyApkPath);
      if (!startedInstall) {
        throw Exception(
          'Kurulum ekranı açılamadı. Tarayıcı ile İndir seçeneğini kullanabilirsiniz.',
        );
      }

      if (dialogOpen && context.mounted) {
        dialogOpen = false;
        Navigator.of(context, rootNavigator: true).pop();
      }
      await dialogFuture;
      return true;
    } catch (e) {
      if (sink != null) {
        try {
          await sink.close();
        } catch (_) {}
      }
      activeClient?.close();
      if (!cancelled) {
        phase.value = _UpdatePhase.error;
        errorText.value =
            'Güncelleme tamamlanamadı: ${e.toString().replaceFirst('Exception: ', '')}';
        await dialogFuture;
      }
      return false;
    } finally {
      activeClient?.close();
      phase.dispose();
      progress.dispose();
      status.dispose();
      errorText.dispose();
      _isBusy = false;
    }
  }
}
