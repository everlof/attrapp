import UIKit

// What a flight is recorded of and played into: Next asks the server for the next item and shows its name, Keep is a
// switch, Level a slider that is dragged, Note a text field typed into, Power what the app is told of Low Power Mode and
// the heat, a URL of its scheme (attrappflight:) is written down when it is opened, and the time the app was opened is
// shown as the app's clock says it. All of it goes into Documents/flight.json after every change, with where each control is on the
// screen, from 0 to 1 as the hardware has it, and the keyboard while it shows, which flight_device.py reads from the
// Mac: it touches the controls there while a flight is recorded, and compares what the replayed flight left behind.
// The server is given with -base URL.
@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting session: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let configuration = UISceneConfiguration(name: nil, sessionRole: session.role)
        configuration.delegateClass = SceneDelegate.self
        return configuration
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
    }

    func scene(_ scene: UIScene, openURLContexts contexts: Set<UIOpenURLContext>) {
        for context in contexts {
            (window?.rootViewController as? FlightController)?.opened(context.url)
        }
    }
}

final class FlightController: UIViewController {
    private let base = UserDefaults.standard.string(forKey: "base") ?? "http://127.0.0.1:5900"
    private let launched = Date()
    private let opened = UILabel()
    private let item = UILabel()
    private let nextOne = UIButton(type: .system)
    private let keep = UISwitch()
    private let level = UISlider()
    private let note = UITextField()
    private let power = UILabel()
    private var keyboard: CGRect?                       // where the keyboard is while it shows, in the screen's space
    private var active: Double?                         // when the app first became active, in seconds of uptime
    private var powers = [[Double]]()                  // each time it was told of either: seconds of uptime, low power, the heat
    private var urls = [[String: Any]]()               // each URL it was asked to open, and when: "at" in seconds of uptime
    private var asked = 0
    private var items = [String]()
    private var levels = [[Double]]()                  // each value the slider reported: seconds of uptime, value, tracking

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        let formatter = ISO8601DateFormatter()
        formatter.timeZone = .current
        opened.text = "opened \(formatter.string(from: launched))"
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
        showPower()
        NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self, self.active == nil else { return }
            self.active = Self.uptime()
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
        let stack = UIStackView(arrangedSubviews: [opened, item, power, note, nextOne, keep, level])
        stack.axis = .vertical
        stack.spacing = 32
        stack.alignment = .center
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            stack.leadingAnchor.constraint(equalTo: view.layoutMarginsGuide.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: view.layoutMarginsGuide.trailingAnchor),
            level.widthAnchor.constraint(equalTo: stack.widthAnchor, multiplier: 0.8),
            note.widthAnchor.constraint(equalTo: stack.widthAnchor, multiplier: 0.8),
        ])
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        save()
    }

    func opened(_ url: URL) {
        urls.append(["at": Self.uptime(), "url": url.absoluteString])
        save()
    }

    private static func uptime() -> Double {
        (ProcessInfo.processInfo.systemUptime * 1000).rounded() / 1000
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
            if let data, let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let found = object["name"] as? String {
                name = found
            }
            DispatchQueue.main.async {
                self.items.append(name)
                self.item.text = "item \(round): \(name)"
                self.save()
            }
        }.resume()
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

    private func save() {
        let thumb = level.thumbRect(forBounds: level.bounds, trackRect: level.trackRect(forBounds: level.bounds), value: level.value)
        var frames: [String: Any] = ["next": onScreen(nextOne.bounds, of: nextOne), "keep": onScreen(keep.bounds, of: keep),
                                     "level": onScreen(level.bounds, of: level), "levelThumb": onScreen(thumb, of: level),
                                     "note": onScreen(note.bounds, of: note)]
        if let keyboard {
            frames["keyboard"] = onScreen(keyboard)
        }
        let said: [String: Any] = [
            "pid": Int(ProcessInfo.processInfo.processIdentifier), "opened": opened.text ?? "", "asked": asked, "items": items,
            "item": item.text ?? "", "kept": keep.isOn, "level": (Double(level.value) * 10000).rounded() / 10000, "levels": levels,
            "note": note.text ?? "", "editing": note.isFirstResponder, "frames": frames, "active": active ?? -1,
            "lowPower": ProcessInfo.processInfo.isLowPowerModeEnabled, "thermal": ProcessInfo.processInfo.thermalState.rawValue, "powers": powers,
            "urls": urls,
        ]
        guard let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first,
              let data = try? JSONSerialization.data(withJSONObject: said, options: [.sortedKeys]) else { return }
        try? data.write(to: documents.appendingPathComponent("flight.json"), options: .atomic)
    }
}
