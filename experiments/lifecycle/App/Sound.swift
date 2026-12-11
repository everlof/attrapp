import AVFoundation
import CoreBluetooth
import UIKit

// Sound and a peripheral, for the build with the audio and bluetooth-central background modes (LifecycleAudio; TODO
// T76). An app with the audio mode runs on in the background while it plays, on a phone, and is suspended once it has
// stopped; one with bluetooth-central is woken when a peripheral it is connected to has news for it. The Mac has the app
// play by a Darwin notification while it is in front; what it plays is silence, so that nothing is heard on the Mac,
// for as many seconds as Documents/plan.json says ("play", 12 by default). The engine is made for the play and let go
// after it, as an app that plays now and then does; each play and its end are written down.
final class Playing {
    static let shared = Playing()
    static let name = "dev.scratch.simulacrum.lifecycle.play"
    private var engine: AVAudioEngine?
    private var player: AVAudioPlayerNode?

    func listen() {
        CFNotificationCenterAddObserver(CFNotificationCenterGetDarwinNotifyCenter(), nil, { _, _, _, _, _ in
            DispatchQueue.main.async { Playing.shared.play() }
        }, Playing.name as CFString, nil, .deliverImmediately)
    }

    func play() {
        guard engine == nil else { return }
        let seconds = Life.shared.plan()["play"] as? Double ?? 12
        let engine = AVAudioEngine(), player = AVAudioPlayerNode()
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: nil)
        let format = player.outputFormat(forBus: 0)
        guard let silence = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(seconds * format.sampleRate)) else { return }
        silence.frameLength = silence.frameCapacity      // a new buffer is zeros: silence
        do {
            try AVAudioSession.sharedInstance().setCategory(.playback)
            try AVAudioSession.sharedInstance().setActive(true)
            try engine.start()
        } catch {
            Life.shared.record("audio.failed", ["error": String(describing: error)])
            return
        }
        self.engine = engine
        self.player = player
        player.scheduleBuffer(silence, completionCallbackType: .dataPlayedBack) { _ in
            DispatchQueue.main.async { self.stop() }
        }
        player.play()
        Life.shared.record("audio.started", ["seconds": seconds])
    }

    func stop() {
        player?.stop()
        engine?.stop()
        player = nil
        engine = nil
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        Life.shared.record("audio.stopped")
    }
}

// A heart-rate strap's measurements, where the app has bluetooth-central. The Mac has it connect and subscribe by a
// Darwin notification while it is in front, and let the strap go by another, so that the strap's news comes in the one
// step that waits for it. In a Simulator only with attrapp's Bluetooth library and a host that plays the strap
// (bluetooth/peripherals.py); CoreBluetooth there says "unsupported" otherwise, which is written down too.
final class Strap: NSObject, CBCentralManagerDelegate, CBPeripheralDelegate {
    static let shared = Strap()
    static let name = "dev.scratch.simulacrum.lifecycle.strap"
    static let end = "dev.scratch.simulacrum.lifecycle.strap.end"
    private var manager: CBCentralManager?
    private var strap: CBPeripheral?

    func listen() {
        let modes = Bundle.main.object(forInfoDictionaryKey: "UIBackgroundModes") as? [String] ?? []
        guard modes.contains("bluetooth-central") else { return }
        let center = CFNotificationCenterGetDarwinNotifyCenter()
        CFNotificationCenterAddObserver(center, nil, { _, _, _, _, _ in
            DispatchQueue.main.async { Strap.shared.start() }
        }, Strap.name as CFString, nil, .deliverImmediately)
        CFNotificationCenterAddObserver(center, nil, { _, _, _, _, _ in
            DispatchQueue.main.async { Strap.shared.stop() }
        }, Strap.end as CFString, nil, .deliverImmediately)
    }

    func start() {
        guard let manager else {
            manager = CBCentralManager(delegate: self, queue: nil)
            return
        }
        if manager.state == .poweredOn && strap == nil { manager.scanForPeripherals(withServices: [CBUUID(string: "180D")]) }
    }

    func stop() {
        guard let strap else { return }
        manager?.cancelPeripheralConnection(strap)
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        Life.shared.record("bluetooth.state", ["state": central.state.rawValue])
        if central.state == .poweredOn { central.scanForPeripherals(withServices: [CBUUID(string: "180D")]) }
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?) {
        strap = nil
        Life.shared.record("bluetooth.disconnected", ["error": error.map { String(describing: $0) } ?? ""])
    }

    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral, advertisementData: [String: Any], rssi: NSNumber) {
        guard strap == nil else { return }
        central.stopScan()
        strap = peripheral
        peripheral.delegate = self
        central.connect(peripheral)
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        Life.shared.record("bluetooth.connected", ["name": peripheral.name ?? ""])
        peripheral.discoverServices([CBUUID(string: "180D")])
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        for service in peripheral.services ?? [] { peripheral.discoverCharacteristics([CBUUID(string: "2A37")], for: service) }
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?) {
        for characteristic in service.characteristics ?? [] { peripheral.setNotifyValue(true, for: characteristic) }
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateNotificationStateFor characteristic: CBCharacteristic, error: Error?) {
        Life.shared.record("bluetooth.subscribed", ["notifying": characteristic.isNotifying])
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic, error: Error?) {
        Life.shared.record("bluetooth.notified", ["value": (characteristic.value ?? Data()).map { String(format: "%02x", $0) }.joined()])
    }
}
