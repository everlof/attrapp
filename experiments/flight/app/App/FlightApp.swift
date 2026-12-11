import AVFoundation
import Contacts
import CoreBluetooth
import CoreLocation
import CoreMotion
import CoreNFC
import EventKit
import MachO
import Photos
import Speech
import UIKit
import UserNotifications

// What a flight is recorded of and played into: Next asks the server for the next item and shows its name, Keep is a
// switch, Level a slider that is dragged, Note a text field typed into, Power what the app is told of Low Power Mode
// and the heat, a URL of its scheme (attrappflight:) is written down when it is opened, one that opened the app
// among them, so is each shake and each time the app is told that the time changed, with the wall clock then, and
// the time the app was opened is shown as the app's clock says it, with how often it was opened in this installation
// (its defaults) and when first (a file of its own), and what it was told of its permissions when it opened, and
// each place it was told once it may know where it is, and each appearance, light or dark; Ask asks for
// notifications, and each notification it is told of in front is written down too, and once it is active, if it may
// know the motion, the activity, how long it had gone on and the steps of the half minute before, and if it may listen
// with attrapp's audio in it, the level and the pitch of a second of the microphone, and whether it can read NFC and
// what the tag near it holds; each activity it is told after, what Listen hears and Read reads when tapped, and how
// each NFC session ended, are written down with their times, and so is each QR code its back camera reads, when it is
// opened with -camera YES and attrapp's camera gives it pictures, and what a heart-rate strap tells it, when it is
// opened with -bluetooth YES and attrapp's Bluetooth has a host that plays one, and each change of the photo library's
// answer and of how many pictures it may see, when it is opened with -photos YES. All of it goes into
// Documents/flight.json after every change, and into flight-PID.json for each of its processes, with where each
// control is on the screen, from 0 to 1 as the hardware has it, and the keyboard while it shows, which
// flight_device.py reads from the Mac: it touches the controls there while a flight is recorded, and compares what
// the replayed flight left behind.
// The server is given with -base URL. Two faults are kept in it on purpose, for a flight that ends in a crash (tagged).
@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting session: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let configuration = UISceneConfiguration(name: nil, sessionRole: session.role)
        configuration.delegateClass = SceneDelegate.self
        return configuration
    }
}

// The microphone's samples, added on the audio's own thread and read on the main one.
final class Samples: @unchecked Sendable {
    private let lock = NSLock()
    private var samples = [Float]()

    func add(_ data: UnsafePointer<Float>, _ count: Int) {
        lock.lock()
        samples.append(contentsOf: UnsafeBufferPointer(start: data, count: count))
        lock.unlock()
    }

    var all: [Float] {
        lock.lock()
        defer { lock.unlock() }
        return samples
    }
}

// A session's messages, read once: it ends itself after the first tag (NFCError 204), or after its time with none
// (201). Each record is its URL or its text.
final class Tags: NSObject, NFCNDEFReaderSessionDelegate {
    private let told: ([String]?, Int?) -> Void

    init(told: @escaping ([String]?, Int?) -> Void) {
        self.told = told
    }

    func readerSession(_ session: NFCNDEFReaderSession, didDetectNDEFs messages: [NFCNDEFMessage]) {
        told(messages.flatMap(\.records).map { $0.wellKnownTypeURIPayload()?.absoluteString ?? $0.wellKnownTypeTextPayload().0 ?? "record" }, nil)
    }

    func readerSession(_ session: NFCNDEFReaderSession, didInvalidateWithError error: Error) {
        told(nil, (error as NSError).code)
    }
}

// A heart-rate strap, found, connected to and followed as such apps do (bluetooth/app's Pulse), through attrapp's
// Bluetooth, whose host plays it in a Simulator (bluetooth/peripherals.py) and in a replay the flight's own host. What
// it is told is said in turn: each state of the central, the strap found, where it sits, its battery, the answer to a
// write to its control point, each rate, and a disconnection with its error.
final class Strap: NSObject, CBCentralManagerDelegate, CBPeripheralDelegate {
    private static let heartRate = CBUUID(string: "180D"), battery = CBUUID(string: "180F")
    private static let measurement = CBUUID(string: "2A37"), place = CBUUID(string: "2A38"), control = CBUUID(string: "2A39"),
                       level = CBUUID(string: "2A19")
    private let told: (String, Any) -> Void
    private var central: CBCentralManager?
    private var strap: CBPeripheral?

    init(told: @escaping (String, Any) -> Void) {
        self.told = told
        super.init()
        central = CBCentralManager(delegate: self, queue: .main)
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        told("state", central.state.rawValue)
        if central.state == .poweredOn {
            central.scanForPeripherals(withServices: [Self.heartRate])
        }
    }

    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral, advertisementData: [String: Any],
                        rssi RSSI: NSNumber) {
        guard strap == nil else { return }
        strap = peripheral
        told("found", peripheral.name ?? "a strap")
        central.stopScan()
        central.connect(peripheral)
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        peripheral.delegate = self
        peripheral.discoverServices([Self.heartRate, Self.battery])
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?) {
        strap = nil
        told("disconnected", (error as NSError?)?.code ?? 0)
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        for service in peripheral.services ?? [] {
            peripheral.discoverCharacteristics(nil, for: service)
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?) {
        for characteristic in service.characteristics ?? [] {
            switch characteristic.uuid {
            case Self.measurement: peripheral.setNotifyValue(true, for: characteristic)
            case Self.place, Self.level: peripheral.readValue(for: characteristic)
            case Self.control: peripheral.writeValue(Data([0x01]), for: characteristic, type: .withResponse)
            default: break
            }
        }
    }

    // A Heart Rate Measurement is a byte of flags, then the rate in one byte, or in two (little-endian) when bit 0 is set.
    func peripheral(_ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic, error: Error?) {
        guard error == nil, let bytes = characteristic.value.map([UInt8].init), let first = bytes.first else { return }
        switch characteristic.uuid {
        case Self.measurement where bytes.count >= (first & 1 == 0 ? 2 : 3):
            told("rate", first & 1 == 0 ? Int(bytes[1]) : Int(bytes[1]) | Int(bytes[2]) << 8)
        case Self.place: told("where", Int(first))
        case Self.level: told("battery", Int(first))
        default: break
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didWriteValueFor characteristic: CBCharacteristic, error: Error?) {
        told("written", (error as NSError?)?.code ?? 0)
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options connectionOptions: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: scene)
        window.rootViewController = FlightController()
        window.makeKeyAndVisible()
        self.window = window
        self.scene(scene, openURLContexts: connectionOptions.urlContexts)   // a URL that opened the app
    }

    func scene(_ scene: UIScene, openURLContexts contexts: Set<UIOpenURLContext>) {
        for context in contexts {
            (window?.rootViewController as? FlightController)?.opened(context.url)
        }
    }
}

final class FlightController: UIViewController, CLLocationManagerDelegate, UNUserNotificationCenterDelegate,
                              AVCaptureMetadataOutputObjectsDelegate, PHPhotoLibraryChangeObserver {
    private let base = UserDefaults.standard.string(forKey: "base") ?? "http://127.0.0.1:5900"
    private let launched = Date()
    // The stand-ins' libraries it was opened with, which the device's home screen put into it before it ran.
    private let libraries: [String] = (0..<_dyld_image_count()).compactMap { index in
        guard let path = _dyld_get_image_name(index) else { return nil }
        let name = (String(cString: path) as NSString).lastPathComponent
        return name.hasPrefix("attrapp-") && name.hasSuffix(".dylib") ? name : nil
    }.sorted()
    private let opened = UILabel()
    private let item = UILabel()
    private let nextOne = UIButton(type: .system)
    private let keep = UISwitch()
    private let level = UISlider()
    private let note = UITextField()
    private let power = UILabel()
    private let ask = UIButton(type: .system)
    private let pinchArea = UIView()                    // a view of its own, so that no other touch goes through its pinch
    private var keyboard: CGRect?                       // where the keyboard is while it shows, in the screen's space
    private var active: Double?                         // when the app first became active, in seconds of uptime
    private var powers = [[Double]]()                  // each time it was told of either: seconds of uptime, low power, the heat
    private var urls = [[String: Any]]()               // each URL it was asked to open, and when: "at" in seconds of uptime
    private var asked = 0
    private var items = [String]()
    private var levels = [[Double]]()                  // each value the slider reported: seconds of uptime, value, tracking
    private var shakes = [Double]()                    // each shake, in seconds of uptime
    private var clocks = [[Double]]()                  // each time it was told the time changed: seconds of uptime, the wall clock
    private var openings = 0                           // how often it was opened in this installation, kept in its defaults
    private var first = ""                             // when it was first opened, kept in Documents/first.txt
    private var permissions = [String: Int]()          // what it was told of each permission when it opened; location's since
    private let location = CLLocationManager()
    private var places = [[Double]]()                  // each new place it was told: seconds of uptime, latitude, longitude
    private var appearances = [[Double]]()             // each appearance it was told: seconds of uptime, 1 for light or 2 for dark
    private var sizes = [[Any]]()                      // each text size it was told: seconds of uptime, the category's name
    private var contrasts = [[Double]]()               // each contrast it was told: seconds of uptime, 0 normal or 1 high
    private var allowed: Bool?                          // the system's answer when Ask asked for notifications
    private var notifying: Int?                         // what it was told of notifications when it opened: UNAuthorizationStatus
    private var notifications = [[String: Any]]()      // each notification it was told of in front: "at" in seconds of uptime, its title
    private var pinches = [[Double]]()                 // each change of a two-finger pinch: seconds of uptime, its scale, its state
    private let motionActivity = CMMotionActivityManager()
    private let pedometer = CMPedometer()
    private var walk = [String: Any]()                 // what it was told of the motion once active: "activity", "for", "steps"
    private var heard = [Double]()                     // what the microphone heard once active: the level in dB, the pitch in Hz
    private var listening: AVAudioEngine?
    private var read = [String: Any]()                 // NFC once active: "available", the tag's "records", how the session "ended"
    private var reading: (session: NFCNDEFReaderSession, delegate: Tags)?
    private var activities = [[Any]]()                 // each activity it was told, in turn: seconds of uptime, its name
    private var hearings = [[Double]]()                // each time Listen was tapped: seconds of uptime, the level, the pitch
    private var reads = [[Any]]()                      // each tag read after Read was tapped: seconds of uptime, its records
    private var sessionEnds = [[Any]]()                // each NFC session's end, in turn: seconds of uptime, NFCError's code
    private let capture = AVCaptureSession()           // the back camera, when it was opened with -camera YES
    private var codes = [[Any]]()                      // each code it read that differs from the one before: seconds of uptime, its text
    private var strap: Strap?                          // a heart-rate strap, when it was opened with -bluetooth YES
    private var bluetooth = [[Any]]()                  // what the strap's central was told, in turn: seconds of uptime, what, its value
    private var photos = [[Any]]()                     // each change, when opened with -photos YES: seconds of uptime, the photo
                                                       // library's PHAuthorizationStatus, how many pictures it may see (-1: none)
    private var pictures = -1                          // how many it may see, counted when it may first and at each change
    private var watchingPhotos = false
    private let readAgain = UIButton(type: .system)
    private let listenAgain = UIButton(type: .system)

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        let formatter = ISO8601DateFormatter()
        formatter.timeZone = .current
        opened.text = "opened \(formatter.string(from: launched))"
        openings = UserDefaults.standard.integer(forKey: "openings") + 1
        UserDefaults.standard.set(openings, forKey: "openings")
        if let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first {
            let kept = documents.appendingPathComponent("first.txt")
            first = (try? String(contentsOf: kept, encoding: .utf8)) ?? formatter.string(from: launched)
            try? first.write(to: kept, atomically: true, encoding: .utf8)
        }
        permissions = ["contacts": CNContactStore.authorizationStatus(for: .contacts).rawValue,
                       "calendar": EKEventStore.authorizationStatus(for: .event).rawValue,
                       "photos": PHPhotoLibrary.authorizationStatus(for: .readWrite).rawValue,
                       "motion": CMMotionActivityManager.authorizationStatus().rawValue,
                       // and two that `simctl privacy` does not give (flight_device.py, flightaccess)
                       "camera": AVCaptureDevice.authorizationStatus(for: .video).rawValue,
                       "speech": SFSpeechRecognizer.authorizationStatus().rawValue]
        location.delegate = self                        // told its status once it is known, and at each change
        UNUserNotificationCenter.current().delegate = self  // told of each notification that comes while it is in front
        // Notifications' answer as it stands when the app opens. Opened with -quietly YES, it first asks to send them
        // quietly, which the system allows with no question, so that an answer is there before a flight (flight_device.py).
        let told = { [weak self] in
            UNUserNotificationCenter.current().getNotificationSettings { settings in
                DispatchQueue.main.async {
                    self?.notifying = settings.authorizationStatus.rawValue
                    self?.save()
                }
            }
        }
        if UserDefaults.standard.bool(forKey: "quietly") {
            UNUserNotificationCenter.current().requestAuthorization(options: [.provisional]) { _, _ in told() }
        } else {
            told()
        }
        if UserDefaults.standard.bool(forKey: "camera") {
            look()
        }
        if UserDefaults.standard.bool(forKey: "bluetooth") {
            strap = Strap { [weak self] what, value in
                self?.bluetooth.append([Self.uptime(), what, value])
                self?.save()
            }
        }
        if UserDefaults.standard.bool(forKey: "photos") {
            // Nothing tells an app that `simctl privacy` changed its answer, so it is looked at four times a second.
            Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in self?.lookAtPhotos(again: false) }
            lookAtPhotos(again: false)
        }
        registerForTraitChanges([UITraitUserInterfaceStyle.self]) { (controller: FlightController, _: UITraitCollection) in
            controller.toldAppearance()
        }
        let looks: [UITrait] = [UITraitPreferredContentSizeCategory.self, UITraitAccessibilityContrast.self]
        registerForTraitChanges(looks) { (controller: FlightController, _: UITraitCollection) in
            controller.toldLook()
        }
        opened.accessibilityIdentifier = "opened"
        item.text = "no item yet"
        item.accessibilityIdentifier = "item"
        nextOne.setTitle("Next", for: .normal)
        nextOne.titleLabel?.font = .preferredFont(forTextStyle: .title2)
        nextOne.accessibilityIdentifier = "next"
        nextOne.addAction(UIAction { [weak self] _ in self?.askForTheNext() }, for: .touchUpInside)
        keep.accessibilityIdentifier = "keep"
        keep.addAction(UIAction { [weak self] _ in self?.save() }, for: .valueChanged)
        level.accessibilityIdentifier = "level"
        level.addAction(UIAction { [weak self] _ in
            guard let self else { return }
            self.levels.append([(ProcessInfo.processInfo.systemUptime * 1000).rounded() / 1000, (Double(self.level.value) * 10000).rounded() / 10000,
                                self.level.isTracking ? 1 : 0])
            self.save()
        }, for: .valueChanged)
        note.placeholder = "a note"
        note.borderStyle = .roundedRect
        note.accessibilityIdentifier = "note"
        note.autocorrectionType = .no                   // what is typed is what the keys say, in the flight and its replay
        note.spellCheckingType = .no
        note.autocapitalizationType = .none
        note.addAction(UIAction { [weak self] _ in self?.save() }, for: .editingChanged)
        power.accessibilityIdentifier = "power"
        ask.setTitle("Ask", for: .normal)
        ask.titleLabel?.font = .preferredFont(forTextStyle: .title2)
        ask.accessibilityIdentifier = "ask"
        ask.addAction(UIAction { [weak self] _ in self?.askForNotifications() }, for: .touchUpInside)
        readAgain.setTitle("Read", for: .normal)
        readAgain.titleLabel?.font = .preferredFont(forTextStyle: .title2)
        readAgain.accessibilityIdentifier = "read"
        readAgain.addAction(UIAction { [weak self] _ in
            self?.readTags { records in
                self?.reads.append([Self.uptime(), records])
            }
        }, for: .touchUpInside)
        listenAgain.setTitle("Listen", for: .normal)
        listenAgain.titleLabel?.font = .preferredFont(forTextStyle: .title2)
        listenAgain.accessibilityIdentifier = "listen"
        listenAgain.addAction(UIAction { [weak self] _ in
            let tapped = Self.uptime()
            self?.listen { said in
                self?.hearings.append([tapped] + said)
            }
        }, for: .touchUpInside)
        pinchArea.backgroundColor = .secondarySystemBackground
        pinchArea.layer.cornerRadius = 12
        pinchArea.accessibilityIdentifier = "pinch"
        pinchArea.addGestureRecognizer(UIPinchGestureRecognizer(target: self, action: #selector(pinched(_:))))
        showPower()
        UIApplication.shared.applicationSupportsShakeToEdit = false  // a shake is the app's, not an undo of the note's
        NotificationCenter.default.addObserver(forName: UIApplication.significantTimeChangeNotification, object: nil, queue: .main) { [weak self] _ in
            self?.clocks.append([Self.uptime(), Date().timeIntervalSince1970.rounded()])
            self?.save()
        }
        NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self, self.active == nil else { return }
            self.active = Self.uptime()
            self.toldAppearance()
            self.toldLook()
            self.askForTheMotion()
            self.listen { said in
                self.heard = said
            }
            self.read["available"] = NFCNDEFReaderSession.readingAvailable
            self.readTags { records in
                self.read["records"] = records
            }
            self.save()
        }
        for name in [Notification.Name.NSProcessInfoPowerStateDidChange, ProcessInfo.thermalStateDidChangeNotification] {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                guard let self else { return }
                let info = ProcessInfo.processInfo
                self.powers.append([Self.uptime(), info.isLowPowerModeEnabled ? 1 : 0, Double(info.thermalState.rawValue)])
                self.showPower()
                self.save()
            }
        }
        NotificationCenter.default.addObserver(forName: UIResponder.keyboardDidShowNotification, object: nil, queue: .main) { [weak self] shown in
            self?.keyboard = (shown.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? NSValue)?.cgRectValue
            self?.save()
        }
        NotificationCenter.default.addObserver(forName: UIResponder.keyboardDidHideNotification, object: nil, queue: .main) { [weak self] _ in
            self?.keyboard = nil
            self?.save()
        }
        let stack = UIStackView(arrangedSubviews: [pinchArea, opened, item, power, note, nextOne, keep, level])
        stack.axis = .vertical
        stack.spacing = 32
        stack.alignment = .center
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        ask.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(ask)                            // above the keyboard, which the note's typing leaves up
        let again = UIStackView(arrangedSubviews: [readAgain, listenAgain])     // and so are these
        again.spacing = 24
        again.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(again)
        NSLayoutConstraint.activate([
            ask.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 16),
            ask.trailingAnchor.constraint(equalTo: view.layoutMarginsGuide.trailingAnchor),
            again.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 16),
            again.leadingAnchor.constraint(equalTo: view.layoutMarginsGuide.leadingAnchor),
            stack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            stack.leadingAnchor.constraint(equalTo: view.layoutMarginsGuide.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: view.layoutMarginsGuide.trailingAnchor),
            level.widthAnchor.constraint(equalTo: stack.widthAnchor, multiplier: 0.8),
            note.widthAnchor.constraint(equalTo: stack.widthAnchor, multiplier: 0.8),
            pinchArea.widthAnchor.constraint(equalTo: stack.widthAnchor, multiplier: 0.8),
            pinchArea.heightAnchor.constraint(equalToConstant: 100),
        ])
    }

    @objc private func pinched(_ pinch: UIPinchGestureRecognizer) {
        pinches.append([Self.uptime(), (Double(pinch.scale) * 10000).rounded() / 10000, Double(pinch.state.rawValue)])
        save()
    }

    override var canBecomeFirstResponder: Bool { true }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        becomeFirstResponder()
    }

    override func motionEnded(_ motion: UIEvent.EventSubtype, with event: UIEvent?) {
        if motion == .motionShake {
            shakes.append(Self.uptime())
            save()
        }
        super.motionEnded(motion, with: event)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        save()
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        permissions["location"] = Int(manager.authorizationStatus.rawValue)
        if [.authorizedWhenInUse, .authorizedAlways].contains(manager.authorizationStatus) {
            manager.startUpdatingLocation()
        }
        save()
    }

    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        for each in locations {
            let place = [(each.coordinate.latitude * 100000).rounded() / 100000, (each.coordinate.longitude * 100000).rounded() / 100000]
            if places.last.map({ Array($0.dropFirst()) }) != place {
                places.append([Self.uptime()] + place)
            }
        }
        save()
    }

    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        // A device that has no place says so; CoreLocation goes on asking.
    }

    // The activity it is told first, and how long it had gone on by the app's clock when it was told, and the steps the
    // pedometer counted in the half minute before. Asked only with Motion & Fitness allowed already, so that no question
    // of the system's comes where a journey does not wait for one.
    private func askForTheMotion() {
        guard CMMotionActivityManager.authorizationStatus() == .authorized else { return }
        motionActivity.startActivityUpdates(to: .main) { [weak self] activity in
            guard let self, let activity else { return }
            let name = activity.walking ? "walking" : activity.running ? "running" : activity.stationary ? "stationary" : "other"
            if self.activities.last?[1] as? String != name {
                self.activities.append([Self.uptime(), name])
            }
            if self.walk["activity"] == nil {
                self.walk["activity"] = name
                self.walk["for"] = (Date().timeIntervalSince(activity.startDate) * 10).rounded() / 10
            }
            self.save()
        }
        let now = Date()
        pedometer.queryPedometerData(from: now.addingTimeInterval(-30), to: now) { data, _ in
            DispatchQueue.main.async { [weak self] in
                self?.walk["steps"] = data?.numberOfSteps.intValue ?? -1
                self?.save()
            }
        }
    }

    // A second and a half of the microphone, the first quarter left out: its RMS level, and its pitch from how often it
    // crosses nought, which a tone has. Only with the microphone allowed already, and with attrapp's audio library in
    // the process, which says so with AttrappAudioMicrophone: without it a process in a Simulator that records reaches
    // the Mac's own microphone, and the Mac asks on its own screen. THEN is given the level and the pitch.
    private func listen(_ then: @escaping ([Double]) -> Void) {
        guard dlsym(UnsafeMutableRawPointer(bitPattern: -2), "AttrappAudioMicrophone") != nil,
              AVAudioApplication.shared.recordPermission == .granted, listening == nil else { return }
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker])
        try? session.setActive(true)
        let engine = AVAudioEngine()
        let input = engine.inputNode
        let format = input.inputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else { return }
        let samples = Samples()
        input.installTap(onBus: 0, bufferSize: 4096, format: format) { buffer, _ in
            if let data = buffer.floatChannelData { samples.add(data[0], Int(buffer.frameLength)) }
        }
        guard (try? engine.start()) != nil else {
            input.removeTap(onBus: 0)
            return
        }
        listening = engine
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { [weak self] in
            engine.stop()
            input.removeTap(onBus: 0)
            let all = Array(samples.all.dropFirst(Int(format.sampleRate / 4)))
            guard let self, all.count > 1000 else { return }
            let rms = (all.reduce(0.0) { $0 + Double($1) * Double($1) } / Double(all.count)).squareRoot()
            var crossings = 0
            for index in 1..<all.count where (all[index - 1] < 0) != (all[index] < 0) {
                crossings += 1
            }
            then([rms > 0 ? (200 * log10(rms)).rounded() / 10 : -200, (Double(crossings) / 2 / (Double(all.count) / format.sampleRate)).rounded()])
            self.listening = nil
            self.save()
        }
    }

    // What a tag near holds, read once, where NFC can be read: in a Simulator only with attrapp's NFC library in the
    // process, without which CoreNFC there says it cannot. With no tag near the session waits, and ends after its time
    // as on a phone; a Simulator draws no sheet for it. THEN is given the records; the first session's end is kept.
    private func readTags(_ then: @escaping ([String]) -> Void) {
        guard NFCNDEFReaderSession.readingAvailable, reading == nil else { return }
        let tags = Tags { [weak self] records, code in
            DispatchQueue.main.async {
                guard let self else { return }
                if let records { then(records) }
                if let code {
                    self.read["ended"] = self.read["ended"] ?? code
                    self.sessionEnds.append([Self.uptime(), code])
                    self.reading = nil
                }
                self.save()
            }
        }
        let session = NFCNDEFReaderSession(delegate: tags, queue: nil, invalidateAfterFirstRead: true)
        session.alertMessage = "Hold a tag near"
        reading = (session, tags)
        session.begin()
    }

    private func askForNotifications() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { granted, _ in
            DispatchQueue.main.async { [weak self] in
                self?.allowed = granted
                self?.save()
            }
        }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        let told: [String: Any] = ["at": (ProcessInfo.processInfo.systemUptime * 1000).rounded() / 1000, "title": notification.request.content.title]
        DispatchQueue.main.async { [weak self] in
            self?.notifications.append(told)
            self?.save()
        }
        completionHandler([.banner, .list])
    }

    func opened(_ url: URL) {
        urls.append(["at": Self.uptime(), "url": url.absoluteString])
        save()
    }

    // The back camera's QR codes, read as a reader of them is written: a capture session with a metadata output. In a
    // Simulator only attrapp's camera gives it pictures (camera_device.py); a flight keeps what its host showed.
    private func look() {
        guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back),
              let input = try? AVCaptureDeviceInput(device: device) else { return }
        let found = AVCaptureMetadataOutput()
        capture.beginConfiguration()
        if capture.canAddInput(input) { capture.addInput(input) }
        if capture.canAddOutput(found) {
            capture.addOutput(found)
            found.setMetadataObjectsDelegate(self, queue: .main)
            found.metadataObjectTypes = [.qr].filter { found.availableMetadataObjectTypes.contains($0) }
        }
        capture.commitConfiguration()
        DispatchQueue.global(qos: .userInitiated).async { [capture] in capture.startRunning() }
    }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput metadataObjects: [AVMetadataObject], from connection: AVCaptureConnection) {
        guard let text = (metadataObjects.first as? AVMetadataMachineReadableCodeObject)?.stringValue,
              text != codes.last?[1] as? String else { return }
        codes.append([Self.uptime(), text])
        save()
    }

    private static func uptime() -> Double {
        (ProcessInfo.processInfo.systemUptime * 1000).rounded() / 1000
    }

    // The photo library's answer and the pictures it lets the app see, which are counted again when the library tells
    // the app they changed, as `simctl addmedia` changes them.
    private func lookAtPhotos(again: Bool) {
        let status = PHPhotoLibrary.authorizationStatus(for: .readWrite)
        let may = status == .authorized || status == .limited
        if may && !watchingPhotos {
            watchingPhotos = true
            PHPhotoLibrary.shared().register(self)
        }
        pictures = !may ? -1 : again || pictures < 0 ? PHAsset.fetchAssets(with: .image, options: nil).count : pictures
        if let last = photos.last, last[1] as? Int == status.rawValue, last[2] as? Int == pictures { return }
        photos.append([Self.uptime(), status.rawValue, pictures])
        save()
    }

    func photoLibraryDidChange(_ changeInstance: PHChange) {
        DispatchQueue.main.async { [weak self] in self?.lookAtPhotos(again: true) }
    }

    private func showPower() {
        let info = ProcessInfo.processInfo
        power.text = "low power \(info.isLowPowerModeEnabled ? "on" : "off"), heat \(info.thermalState.rawValue)"
    }

    private func askForTheNext() {
        asked += 1
        let round = asked
        item.text = "asking for item \(round)"
        save()
        URLSession.shared.dataTask(with: URL(string: "\(base)/item/\(round)")!) { data, response, error in
            var name = "failed \((error as NSError?)?.code ?? (response as? HTTPURLResponse)?.statusCode ?? 0)"
            var answer: [String: Any]?
            if let data, let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let found = object["name"] as? String {
                name = found
                answer = object
            }
            DispatchQueue.main.async {
                let shown = "item \(round): \(name)\(self.tagged(answer))"
                self.items.append(name)
                self.item.text = shown
                self.save()
            }
        }.resume()
    }

    // An item's first tag, or its first part, after its name. The two faults kept on purpose: an answer whose tags are
    // an empty list ends the app at Swift's own trap (index out of range), and one whose parts are, at an exception
    // nobody catches (NSRangeException). Only flight_device.py's crash journey answers so.
    private func tagged(_ answer: [String: Any]?) -> String {
        if let tags = answer?["tags"] as? [String] {
            return " #\(tags[0])"
        }
        if let parts = answer?["parts"] as? NSArray {
            return " (\(parts.object(at: 0)))"
        }
        return ""
    }

    // A rectangle of a view's, or of the screen's own space, from 0 to 1 of the screen as the hardware has it: [x, y,
    // width, height].
    private func onScreen(_ rect: CGRect, of control: UIView? = nil) -> [Double] {
        guard let screen = view.window?.windowScene?.screen else { return [] }
        let fixed = screen.fixedCoordinateSpace
        let at = control.map { $0.convert(rect, to: fixed) } ?? screen.coordinateSpace.convert(rect, to: fixed)
        let size = fixed.bounds.size
        let parts: [CGFloat] = [at.minX / size.width, at.minY / size.height, at.width / size.width, at.height / size.height]
        return parts.map { Double(($0 * 10000).rounded()) / 10000 }
    }

    private func toldAppearance() {
        let style = Double(traitCollection.userInterfaceStyle.rawValue)
        guard appearances.last?[1] != style else { return }
        appearances.append([Self.uptime(), style])
        save()
    }

    private func toldLook() {
        let size = traitCollection.preferredContentSizeCategory.rawValue
        if sizes.last?[1] as? String != size {
            sizes.append([Self.uptime(), size])
        }
        let contrast = traitCollection.accessibilityContrast == .high ? 1.0 : 0.0
        if contrasts.last?[1] != contrast {
            contrasts.append([Self.uptime(), contrast])
        }
        save()
    }

    private func save() {
        let thumb = level.thumbRect(forBounds: level.bounds, trackRect: level.trackRect(forBounds: level.bounds), value: level.value)
        var frames: [String: Any] = ["next": onScreen(nextOne.bounds, of: nextOne), "keep": onScreen(keep.bounds, of: keep),
                                     "level": onScreen(level.bounds, of: level), "levelThumb": onScreen(thumb, of: level),
                                     "note": onScreen(note.bounds, of: note), "ask": onScreen(ask.bounds, of: ask),
                                     "pinch": onScreen(pinchArea.bounds, of: pinchArea), "read": onScreen(readAgain.bounds, of: readAgain),
                                     "listen": onScreen(listenAgain.bounds, of: listenAgain)]
        if let keyboard {
            frames["keyboard"] = onScreen(keyboard)
        }
        let said: [String: Any] = [
            "pid": Int(ProcessInfo.processInfo.processIdentifier), "opened": opened.text ?? "", "asked": asked, "items": items,
            "item": item.text ?? "", "kept": keep.isOn, "level": (Double(level.value) * 10000).rounded() / 10000, "levels": levels,
            "note": note.text ?? "", "editing": note.isFirstResponder, "frames": frames, "active": active ?? -1,
            "lowPower": ProcessInfo.processInfo.isLowPowerModeEnabled, "thermal": ProcessInfo.processInfo.thermalState.rawValue, "powers": powers,
            "urls": urls, "shakes": shakes, "clocks": clocks, "openings": openings, "first": first, "permissions": permissions,
            "places": places, "appearances": appearances, "sizes": sizes, "contrasts": contrasts, "libraries": libraries,
            "allowed": allowed.map { $0 as Any } ?? NSNull(), "notifications": notifications,
            "notifying": notifying.map { $0 as Any } ?? NSNull(),
            "pinches": pinches, "walk": walk, "heard": heard, "read": read, "activities": activities, "hearings": hearings, "reads": reads,
            "codes": codes, "bluetooth": bluetooth, "sessionEnds": sessionEnds, "photos": photos,
        ]
        guard let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first,
              let data = try? JSONSerialization.data(withJSONObject: said, options: [.sortedKeys]) else { return }
        try? data.write(to: documents.appendingPathComponent("flight.json"), options: .atomic)
        try? data.write(to: documents.appendingPathComponent("flight-\(ProcessInfo.processInfo.processIdentifier).json"), options: .atomic)
    }
}
