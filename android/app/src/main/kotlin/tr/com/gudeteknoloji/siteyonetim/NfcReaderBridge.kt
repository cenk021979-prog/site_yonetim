package tr.com.gudeteknoloji.siteyonetim

import android.app.Activity
import android.content.Intent
import android.nfc.NdefRecord
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.nfc.tech.IsoDep
import android.nfc.tech.MifareClassic
import android.nfc.tech.MifareUltralight
import android.nfc.tech.Ndef
import android.nfc.tech.NfcA
import android.nfc.tech.NfcB
import android.nfc.tech.NfcF
import android.nfc.tech.NfcV
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.nio.charset.Charset

/**
 * Süper kullanıcı NFC kart ID (UID) okuyucusu için Android yerel köprüsü.
 *
 * `NfcAdapter.enableReaderMode` kullanarak ekranda sürekli okuma yapar:
 * ISO 14443-A/B, MIFARE Classic/Ultralight, ISO-DEP (DESFire), ISO 15693 (NFC-V) ve FeliCa (NFC-F)
 * etiketlerinin ham UID baytlarını, teknoloji bilgilerini ve varsa NDEF kayıtlarını Flutter'a aktarır.
 */
class NfcReaderBridge(
    private val activity: Activity,
    messenger: BinaryMessenger
) : MethodChannel.MethodCallHandler, EventChannel.StreamHandler {

    companion object {
        const val METHOD_CHANNEL = "tr.com.gudeteknoloji.siteyonetim/nfc_reader"
        const val EVENT_CHANNEL = "tr.com.gudeteknoloji.siteyonetim/nfc_reader_events"

        private val URI_PREFIXES = arrayOf(
            "",
            "http://www.",
            "https://www.",
            "http://",
            "https://",
            "tel:",
            "mailto:",
            "ftp://anonymous:anonymous@",
            "ftp://ftp.",
            "ftps://",
            "sftp://",
            "smb://",
            "nfs://",
            "ftp://",
            "dav://",
            "news:",
            "telnet://",
            "imap:",
            "rtsp://",
            "urn:",
            "pop:",
            "sip:",
            "sips:",
            "tftp:",
            "btspp://",
            "btl2cap://",
            "btgoep://",
            "tcpobex://",
            "irdaobex://",
            "file://",
            "urn:epc:id:",
            "urn:epc:tag:",
            "urn:epc:pat:",
            "urn:epc:raw:",
            "urn:epc:",
            "urn:nfc:"
        )
    }

    private val methodChannel = MethodChannel(messenger, METHOD_CHANNEL)
    private val eventChannel = EventChannel(messenger, EVENT_CHANNEL)
    private val mainHandler = Handler(Looper.getMainLooper())

    @Volatile
    private var eventSink: EventChannel.EventSink? = null

    @Volatile
    private var sessionActive = false

    private val readerCallback = NfcAdapter.ReaderCallback { tag ->
        val payload = extractTagPayload(tag)
        mainHandler.post {
            eventSink?.success(payload)
        }
    }

    init {
        methodChannel.setMethodCallHandler(this)
        eventChannel.setStreamHandler(this)
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "getStatus" -> {
                val adapter = NfcAdapter.getDefaultAdapter(activity)
                result.success(
                    mapOf(
                        "supported" to (adapter != null),
                        "enabled" to (adapter?.isEnabled == true),
                        "continuous" to true
                    )
                )
            }
            "startSession" -> {
                val adapter = NfcAdapter.getDefaultAdapter(activity)
                if (adapter == null) {
                    result.error("NFC_UNSUPPORTED", "Bu cihazda NFC donanımı bulunmuyor.", null)
                    return
                }
                if (!adapter.isEnabled) {
                    result.error("NFC_DISABLED", "NFC kapalı. Cihaz ayarlarından NFC'yi açın.", null)
                    return
                }
                try {
                    sessionActive = true
                    enableReaderMode(adapter)
                    result.success(true)
                } catch (e: Exception) {
                    sessionActive = false
                    result.error("NFC_START_FAILED", e.message ?: "NFC okuyucu başlatılamadı.", null)
                }
            }
            "stopSession" -> {
                sessionActive = false
                disableReaderMode()
                result.success(true)
            }
            "openSettings" -> {
                try {
                    val intent = Intent(Settings.ACTION_NFC_SETTINGS).apply {
                        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    }
                    activity.startActivity(intent)
                    result.success(true)
                } catch (_: Exception) {
                    try {
                        val fallback = Intent(Settings.ACTION_WIRELESS_SETTINGS).apply {
                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        }
                        activity.startActivity(fallback)
                        result.success(true)
                    } catch (e: Exception) {
                        result.error("SETTINGS_ERROR", e.message, null)
                    }
                }
            }
            else -> result.notImplemented()
        }
    }

    override fun onListen(arguments: Any?, events: EventChannel.EventSink?) {
        eventSink = events
    }

    override fun onCancel(arguments: Any?) {
        eventSink = null
    }

    fun onResume() {
        if (!sessionActive) return
        val adapter = NfcAdapter.getDefaultAdapter(activity) ?: return
        if (adapter.isEnabled) {
            try {
                enableReaderMode(adapter)
            } catch (_: Exception) {
                sessionActive = false
            }
        }
    }

    fun onPause() {
        disableReaderMode()
    }

    fun onDestroy() {
        sessionActive = false
        disableReaderMode()
        eventSink = null
        methodChannel.setMethodCallHandler(null)
        eventChannel.setStreamHandler(null)
    }

    private fun enableReaderMode(adapter: NfcAdapter) {
        val flags = NfcAdapter.FLAG_READER_NFC_A or
            NfcAdapter.FLAG_READER_NFC_B or
            NfcAdapter.FLAG_READER_NFC_F or
            NfcAdapter.FLAG_READER_NFC_V or
            NfcAdapter.FLAG_READER_NFC_BARCODE
        val extras = Bundle().apply {
            putInt(NfcAdapter.EXTRA_READER_PRESENCE_CHECK_DELAY, 250)
        }
        adapter.enableReaderMode(activity, readerCallback, flags, extras)
    }

    private fun disableReaderMode() {
        try {
            NfcAdapter.getDefaultAdapter(activity)?.disableReaderMode(activity)
        } catch (_: Exception) {
        }
    }

    private fun extractTagPayload(tag: Tag): Map<String, Any?> {
        val uidBytes = tag.id?.map { it.toInt() and 0xFF } ?: emptyList()
        val techList = tag.techList?.map { it.substringAfterLast('.') } ?: emptyList()

        var atqaHex: String? = null
        var sakHex: String? = null
        var maxTransceive: Int? = null

        try {
            NfcA.get(tag)?.let { nfcA ->
                val atqa = nfcA.atqa
                if (atqa != null && atqa.isNotEmpty()) {
                    atqaHex = atqa.joinToString(":") { "%02X".format(it.toInt() and 0xFF) }
                }
                sakHex = "0x%02X".format(nfcA.sak.toInt() and 0xFF)
                maxTransceive = nfcA.maxTransceiveLength
            }
        } catch (_: Exception) {
        }

        val cardType = detectCardType(tag, techList)
        val ndefRecords = readCachedNdefRecords(tag)

        return mapOf(
            "uidBytes" to uidBytes,
            "techList" to techList,
            "cardType" to cardType,
            "atqa" to atqaHex,
            "sak" to sakHex,
            "maxTransceiveLength" to maxTransceive,
            "ndefRecords" to ndefRecords,
            "timestampMs" to System.currentTimeMillis()
        )
    }

    private fun detectCardType(tag: Tag, techList: List<String>): String {
        try {
            MifareClassic.get(tag)?.let { mc ->
                val family = when (mc.type) {
                    MifareClassic.TYPE_PLUS -> "MIFARE Plus"
                    MifareClassic.TYPE_PRO -> "MIFARE Pro"
                    else -> "MIFARE Classic"
                }
                val sizeLabel = when (mc.size) {
                    MifareClassic.SIZE_MINI -> "Mini"
                    MifareClassic.SIZE_1K -> "1K"
                    MifareClassic.SIZE_2K -> "2K"
                    MifareClassic.SIZE_4K -> "4K"
                    else -> "${mc.size}B"
                }
                return "$family $sizeLabel"
            }
        } catch (_: Exception) {
        }

        try {
            MifareUltralight.get(tag)?.let { mu ->
                return when (mu.type) {
                    MifareUltralight.TYPE_ULTRALIGHT_C -> "MIFARE Ultralight C"
                    MifareUltralight.TYPE_ULTRALIGHT -> "MIFARE Ultralight"
                    else -> "MIFARE Ultralight"
                }
            }
        } catch (_: Exception) {
        }

        if (IsoDep.get(tag) != null) return "ISO-DEP (DESFire / Akıllı Kart)"
        if (NfcV.get(tag) != null) return "ISO 15693 (NFC-V)"
        if (NfcF.get(tag) != null) return "FeliCa (NFC-F)"
        if (NfcB.get(tag) != null) return "ISO 14443-B (NFC-B)"
        if (NfcA.get(tag) != null) return "ISO 14443-A (NFC-A)"
        return techList.firstOrNull() ?: "NFC Kartı"
    }

    private fun readCachedNdefRecords(tag: Tag): List<String> {
        val result = mutableListOf<String>()
        try {
            val ndef = Ndef.get(tag) ?: return result
            val msg = ndef.cachedNdefMessage ?: return result
            for (record in msg.records) {
                val parsed = parseNdefRecord(record)
                if (!parsed.isNullOrBlank()) {
                    result.add(parsed)
                }
            }
        } catch (_: Exception) {
        }
        return result
    }

    private fun parseNdefRecord(record: NdefRecord): String? {
        val payload = record.payload ?: return null
        if (payload.isEmpty()) return null
        return when {
            record.tnf == NdefRecord.TNF_WELL_KNOWN && record.type.contentEquals(NdefRecord.RTD_TEXT) -> {
                val status = payload[0].toInt() and 0xFF
                val langLen = status and 0x3F
                if (1 + langLen >= payload.size) return null
                val charset = if ((status and 0x80) == 0) Charsets.UTF_8 else Charset.forName("UTF-16")
                String(payload, 1 + langLen, payload.size - 1 - langLen, charset).trim()
            }
            record.tnf == NdefRecord.TNF_WELL_KNOWN && record.type.contentEquals(NdefRecord.RTD_URI) -> {
                val prefixIdx = payload[0].toInt() and 0xFF
                val prefix = if (prefixIdx in URI_PREFIXES.indices) URI_PREFIXES[prefixIdx] else ""
                prefix + String(payload, 1, payload.size - 1, Charsets.UTF_8).trim()
            }
            else -> {
                val text = String(payload, Charsets.UTF_8).trim()
                if (text.all { it.code in 32..126 || it.isLetterOrDigit() }) text else null
            }
        }
    }
}
