import Flutter
import UIKit
import CoreNFC

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  private var nfcBridge: IosNfcReaderBridge?

  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
    nfcBridge = IosNfcReaderBridge(messenger: engineBridge.applicationRegistrar.messenger())
  }
}

private final class IosNfcReaderBridge: NSObject, FlutterStreamHandler, NFCTagReaderSessionDelegate {
  private static let methodChannelName = "tr.com.gudeteknoloji.siteyonetim/nfc_reader"
  private static let eventChannelName = "tr.com.gudeteknoloji.siteyonetim/nfc_reader_events"

  private let methodChannel: FlutterMethodChannel
  private let eventChannel: FlutterEventChannel
  private var eventSink: FlutterEventSink?
  private var session: NFCTagReaderSession?

  init(messenger: FlutterBinaryMessenger) {
    methodChannel = FlutterMethodChannel(name: Self.methodChannelName, binaryMessenger: messenger)
    eventChannel = FlutterEventChannel(name: Self.eventChannelName, binaryMessenger: messenger)
    super.init()
    eventChannel.setStreamHandler(self)
    methodChannel.setMethodCallHandler(handle)
  }

  private func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
    switch call.method {
    case "getStatus":
      let available = NFCTagReaderSession.readingAvailable
      result([
        "supported": available,
        "enabled": available,
        "continuous": false
      ])
    case "startSession":
      guard NFCTagReaderSession.readingAvailable else {
        result(FlutterError(code: "NFC_UNSUPPORTED", message: "Bu cihazda NFC okuyucu desteklenmiyor.", details: nil))
        return
      }
      session?.invalidate()
      let newSession = NFCTagReaderSession(
        pollingOption: [.iso14443, .iso15693, .iso18092],
        delegate: self,
        queue: nil
      )
      newSession?.alertMessage = "Kimliğini okumak için NFC kartını telefonun üst kısmına yaklaştırın."
      session = newSession
      newSession?.begin()
      result(true)
    case "stopSession":
      session?.invalidate()
      session = nil
      result(true)
    case "openSettings":
      if let url = URL(string: UIApplication.openSettingsURLString) {
        UIApplication.shared.open(url, options: [:], completionHandler: nil)
      }
      result(true)
    default:
      result(FlutterMethodNotImplemented)
    }
  }

  func onListen(withArguments arguments: Any?, eventSink events: @escaping FlutterEventSink) -> FlutterError? {
    eventSink = events
    return nil
  }

  func onCancel(withArguments arguments: Any?) -> FlutterError? {
    eventSink = nil
    return nil
  }

  func tagReaderSessionDidBecomeActive(_ session: NFCTagReaderSession) {}

  func tagReaderSession(_ session: NFCTagReaderSession, didInvalidateWithError error: Error) {
    self.session = nil
    if let nfcError = error as? NFCReaderError,
       nfcError.code == .readerSessionInvalidationErrorUserCanceled ||
       nfcError.code == .readerSessionInvalidationErrorFirstNDEFTagRead {
      return
    }
    DispatchQueue.main.async {
      self.eventSink?(FlutterError(code: "NFC_SESSION_ERROR", message: error.localizedDescription, details: nil))
    }
  }

  func tagReaderSession(_ session: NFCTagReaderSession, didDetect tags: [NFCTag]) {
    guard let tag = tags.first else { return }
    session.connect(to: tag) { [weak self] error in
      if let error = error {
        session.invalidate(errorMessage: "Kart okunamadı: \(error.localizedDescription)")
        return
      }
      var uidData = Data()
      var cardType = "NFC Kartı"
      var techList: [String] = []

      switch tag {
      case .miFare(let mifare):
        uidData = mifare.identifier
        techList = ["NfcA", "Mifare"]
        switch mifare.mifareFamily {
        case .ultralight: cardType = "MIFARE Ultralight"
        case .plus: cardType = "MIFARE Plus"
        case .desfire: cardType = "MIFARE DESFire"
        default: cardType = "MIFARE"
        }
      case .iso7816(let iso):
        uidData = iso.identifier
        techList = ["IsoDep", "ISO7816"]
        cardType = "ISO 7816 / Akıllı Kart"
      case .iso15693(let iso):
        uidData = iso.identifier
        techList = ["NfcV", "ISO15693"]
        cardType = "ISO 15693 (NFC-V)"
      case .feliCa(let felica):
        uidData = felica.currentIDm
        techList = ["NfcF", "FeliCa"]
        cardType = "FeliCa (NFC-F)"
      @unknown default:
        break
      }

      let payload: [String: Any?] = [
        "uidBytes": uidData.map { Int($0) },
        "techList": techList,
        "cardType": cardType,
        "atqa": nil,
        "sak": nil,
        "maxTransceiveLength": nil,
        "ndefRecords": [String](),
        "timestampMs": Int(Date().timeIntervalSince1970 * 1000)
      ]

      session.alertMessage = "Kart okundu!"
      session.invalidate()
      DispatchQueue.main.async {
        self?.eventSink?(payload)
      }
    }
  }
}
