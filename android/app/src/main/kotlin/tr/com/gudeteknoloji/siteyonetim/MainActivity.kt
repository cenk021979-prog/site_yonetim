package tr.com.gudeteknoloji.siteyonetim

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.net.Uri
import android.media.AudioAttributes
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.annotation.NonNull
import androidx.core.content.FileProvider
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File

class MainActivity : FlutterActivity() {
    private val CHANNEL = "tr.com.gudeteknoloji.siteyonetim/wifi_helper"
    private val PUSH_CHANNEL = "tr.com.gudeteknoloji.siteyonetim/push"
    private val SHARE_CHANNEL = "tr.com.gudeteknoloji.siteyonetim/share_inbox"
    private val APK_INSTALLER_CHANNEL = "tr.com.gudeteknoloji.siteyonetim/apk_installer"
    private var multicastLock: WifiManager.MulticastLock? = null
    private var wifiLock: WifiManager.WifiLock? = null
    private var nfcReaderBridge: NfcReaderBridge? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        createNotificationChannels()
    }

    // Telefon bildirimi (Faz 3b-B, docs/PLATFORM_BELGELER.md B5/B9): sunucu `android.notification.channel_id`
    // ile kanalı seçer; normal duyuru "announcements" (varsayılan önem), acil duyuru "urgent" (yüksek önem).
    // Oluşturma idempotenttir: var olan kanalın kullanıcı ayarları (ses, önem, kapalı) korunur.
    private fun createNotificationChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        try {
            val manager = getSystemService(NotificationManager::class.java) ?: return
            manager.createNotificationChannel(
                NotificationChannel(
                    "announcements",
                    getString(R.string.push_channel_announcements),
                    NotificationManager.IMPORTANCE_DEFAULT
                ).apply { description = getString(R.string.push_channel_announcements_description) }
            )
            manager.createNotificationChannel(
                NotificationChannel(
                    "urgent",
                    getString(R.string.push_channel_urgent),
                    NotificationManager.IMPORTANCE_HIGH
                ).apply { description = getString(R.string.push_channel_urgent_description) }
            )
            // Site yöneticisi için yalnız bilgi: acil olay, sesli güvenlik alarmı değildir.
            // Android var olan kanalın kullanıcı tercihlerini korur.
            manager.createNotificationChannel(
                NotificationChannel("emergency_info", "Site acil bildirimleri", NotificationManager.IMPORTANCE_LOW)
                    .apply {
                        description = "Site içi asansör ve yangın olayları: yönetici bilgi kanalı"
                        setSound(null, null)
                        enableVibration(false)
                    }
            )
            manager.createNotificationChannel(
                NotificationChannel("emergency_alarm", "Site sesli alarmları", NotificationManager.IMPORTANCE_HIGH)
                    .apply {
                        description = "Yangın: seçili blok/site sakinleri. Asansör: yalnız atanmış görevliler."
                        setSound(
                            Uri.parse("android.resource://$packageName/${R.raw.emergency_alarm}"),
                            AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM)
                                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()
                        )
                        enableVibration(true)
                    }
            )
        } catch (e: Exception) {
            e.printStackTrace()
        }
    }

    override fun configureFlutterEngine(@NonNull flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)

        // Telefon bildirimi: Android API düzeyi (13 öncesinde bildirim izni sorulamaz, yalnız ayarlardan açılır).
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, PUSH_CHANNEL).setMethodCallHandler { call, result ->
            if (call.method == "sdkInt") result.success(Build.VERSION.SDK_INT) else result.notImplemented()
        }

        // Paylaş ile gelen dekont (Dalga 2 / 2B): bekleyen tek kaydı bir kez okur / siler (ShareReceiverActivity yazar).
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, SHARE_CHANNEL).setMethodCallHandler { call, result ->
            when (call.method) {
                "take" -> result.success(ShareInbox.take(applicationContext))
                "clear" -> {
                    ShareInbox.clear(applicationContext)
                    result.success(null)
                }
                else -> result.notImplemented()
            }
        }

        // Mağazasız doğrudan APK kurulum köprüsü (FileProvider + bilinmeyen kaynak izni).
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, APK_INSTALLER_CHANNEL).setMethodCallHandler { call, result ->
            when (call.method) {
                "canInstallPackages" -> {
                    val allowed = Build.VERSION.SDK_INT < Build.VERSION_CODES.O ||
                        packageManager.canRequestPackageInstalls()
                    result.success(allowed)
                }
                "openInstallPermissionSettings" -> {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                        val intent = Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES).apply {
                            data = Uri.parse("package:$packageName")
                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        }
                        startActivity(intent)
                    }
                    result.success(true)
                }
                "installApk" -> {
                    val path = call.argument<String>("path")?.trim()
                    if (path.isNullOrEmpty()) {
                        result.error("INVALID_PATH", "APK yolu boş.", null)
                        return@setMethodCallHandler
                    }
                    try {
                        val allowedDir = File(cacheDir, "apk_updates").canonicalFile
                        val apkFile = File(path).canonicalFile
                        val insideAllowed = apkFile.path.startsWith(allowedDir.path + File.separator)
                        if (!insideAllowed || !apkFile.exists() || !apkFile.isFile) {
                            result.error("INVALID_PATH", "APK dosyası bulunamadı veya izinli dizin dışında.", null)
                            return@setMethodCallHandler
                        }
                        val uri = FileProvider.getUriForFile(
                            this,
                            "$packageName.apk_updater.fileprovider",
                            apkFile
                        )
                        val intent = Intent(Intent.ACTION_VIEW).apply {
                            setDataAndType(uri, "application/vnd.android.package-archive")
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        }
                        startActivity(intent)
                        result.success(true)
                    } catch (e: Exception) {
                        result.error("INSTALL_FAILED", e.message, null)
                    }
                }
                else -> result.notImplemented()
            }
        }

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, CHANNEL).setMethodCallHandler { call, result ->
            when (call.method) {
                "bindToWifiNetwork" -> {
                    val success = bindToWifi()
                    result.success(success)
                }
                "unbindNetwork" -> {
                    val success = unbind()
                    result.success(success)
                }
                "isWifiConnected" -> {
                    val connected = isWifiConnected()
                    result.success(connected)
                }
                "acquireMulticastLock" -> {
                    acquireLocks()
                    result.success(true)
                }
                "releaseMulticastLock" -> {
                    releaseLocks()
                    result.success(true)
                }
                else -> {
                    result.notImplemented()
                }
            }
        }

        nfcReaderBridge = NfcReaderBridge(this, flutterEngine.dartExecutor.binaryMessenger)

        acquireLocks()
    }

    private fun acquireLocks() {
        try {
            val wm = applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
            if (wm != null) {
                if (multicastLock == null) {
                    multicastLock = wm.createMulticastLock("site_kapi_kontrol_multicast")
                    multicastLock?.setReferenceCounted(false)
                }
                if (multicastLock?.isHeld == false) {
                    multicastLock?.acquire()
                }

                if (wifiLock == null) {
                    val lockMode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                        WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                    } else {
                        @Suppress("DEPRECATION")
                        WifiManager.WIFI_MODE_FULL_HIGH_PERF
                    }
                    wifiLock = wm.createWifiLock(lockMode, "site_kapi_kontrol_wifilock")
                    wifiLock?.setReferenceCounted(false)
                }
                if (wifiLock?.isHeld == false) {
                    wifiLock?.acquire()
                }
            }
        } catch (e: Exception) {
            e.printStackTrace()
        }
    }

    private fun releaseLocks() {
        try {
            if (multicastLock?.isHeld == true) {
                multicastLock?.release()
            }
            if (wifiLock?.isHeld == true) {
                wifiLock?.release()
            }
        } catch (e: Exception) {
            e.printStackTrace()
        }
    }

    override fun onResume() {
        super.onResume()
        acquireLocks()
        nfcReaderBridge?.onResume()
    }

    override fun onPause() {
        nfcReaderBridge?.onPause()
        releaseLocks()
        super.onPause()
    }

    private fun isWifiConnected(): Boolean {
        try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return false
            for (network in cm.allNetworks) {
                val caps = cm.getNetworkCapabilities(network) ?: continue
                if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                    return true
                }
            }
        } catch (e: Exception) {
            e.printStackTrace()
        }
        return false
    }

    private fun bindToWifi(): Boolean {
        try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return false
            for (network in cm.allNetworks) {
                val caps = cm.getNetworkCapabilities(network) ?: continue
                if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                        return cm.bindProcessToNetwork(network)
                    } else {
                        @Suppress("DEPRECATION")
                        return ConnectivityManager.setProcessDefaultNetwork(network)
                    }
                }
            }
        } catch (e: Exception) {
            e.printStackTrace()
        }
        return false
    }

    private fun unbind(): Boolean {
        try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return false
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                return cm.bindProcessToNetwork(null)
            } else {
                @Suppress("DEPRECATION")
                return ConnectivityManager.setProcessDefaultNetwork(null)
            }
        } catch (e: Exception) {
            e.printStackTrace()
        }
        return false
    }

    override fun onDestroy() {
        nfcReaderBridge?.onDestroy()
        nfcReaderBridge = null
        releaseLocks()
        unbind()
        super.onDestroy()
    }
}

