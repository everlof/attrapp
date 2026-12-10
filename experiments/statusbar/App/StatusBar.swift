import UIKit

// Hides and shows its status bar when the Mac asks, the way an app does: the view controller in charge of the bar
// changes what prefersStatusBarHidden answers and calls setNeedsStatusBarAppearanceUpdate, inside an animation when
// one is asked for, with preferredStatusBarUpdateAnimation saying which. The screen is white from edge to edge and the
// bar's content is dark, so a picture of the top of the screen holds dark pixels only where a bar is drawn.
//
// The Mac writes Documents/command.json, {"step": N, "hidden": true, "animation": "none" | "fade" | "slide"}; the app
// reads it four times a second and acts on a step it has not seen. After it has acted it writes Documents/state.json:
// the step, what it asked for, and what UIKit says of the bar in this scene. The window is a scene's: on iOS 27 UIKit
// stops an app that has not adopted scenes (views-slim-1).
final class Root: UIViewController {
    var hidden = false
    var animation = UIStatusBarAnimation.none
    var step = 0

    override var prefersStatusBarHidden: Bool { hidden }
    override var preferredStatusBarUpdateAnimation: UIStatusBarAnimation { animation }
    override var preferredStatusBarStyle: UIStatusBarStyle { .darkContent }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .white
        Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in self?.readCommand() }
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        save()
    }

    func readCommand() {
        guard let data = try? Data(contentsOf: Self.folder.appendingPathComponent("command.json")),
              let command = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let next = command["step"] as? Int, next != step else { return }
        step = next
        hidden = command["hidden"] as? Bool ?? false
        animation = ["fade": .fade, "slide": .slide][command["animation"] as? String ?? ""] ?? .none
        if animation == .none {
            setNeedsStatusBarAppearanceUpdate()
        } else {
            UIView.animate(withDuration: 0.35) { self.setNeedsStatusBarAppearanceUpdate() }
        }
        // What UIKit says once the change has been made, after the animation.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { self.save() }
    }

    func save() {
        let manager = view.window?.windowScene?.statusBarManager
        let state: [String: Any] = ["step": step, "hidden": hidden, "animation": ["none", "fade", "slide"][animation.rawValue],
                                    "managerHidden": manager?.isStatusBarHidden ?? NSNull(),
                                    "barFrame": manager.map { NSCoder.string(for: $0.statusBarFrame) } ?? NSNull(),
                                    "safeAreaTop": view.safeAreaInsets.top]
        guard let data = try? JSONSerialization.data(withJSONObject: state, options: [.prettyPrinted, .sortedKeys]) else { return }
        try? data.write(to: Self.folder.appendingPathComponent("state.json"), options: .atomic)
    }

    static let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        guard let windowScene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: windowScene)
        window.rootViewController = Root()
        window.makeKeyAndVisible()
        self.window = window
    }
}

final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting session: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let configuration = UISceneConfiguration(name: "Default", sessionRole: session.role)
        configuration.delegateClass = SceneDelegate.self
        return configuration
    }
}

@main
enum Main {
    static func main() {
        UIApplicationMain(CommandLine.argc, CommandLine.unsafeArgv, nil, NSStringFromClass(AppDelegate.self))
    }
}
