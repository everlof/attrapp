import ContactsUI
import PhotosUI
import SafariServices
import StoreKit
import UIKit
import UniformTypeIdentifiers

// Presents one of the system's views at launch (-autoShow NAME) and writes down, five seconds later, what is on the
// screen: whether the view is presented, which classes its view tree holds, and whether a view drawn by another
// process (_UIRemoteView) has arrived in it with a size. Documents/state.json is read from the Mac. The window is a
// scene's: on iOS 27 UIKit stops an app that has not adopted scenes (views-slim-1).
final class Shower {
    static let shared = Shower()
    var note: [String: Any] = [:]

    func view(_ name: String) -> UIViewController? {
        switch name {
        case "share": return UIActivityViewController(activityItems: ["Shared from Views", URL(string: "https://example.com/")!], applicationActivities: nil)
        case "photos":
            var configuration = PHPickerConfiguration()
            configuration.selectionLimit = 1
            return PHPickerViewController(configuration: configuration)
        case "documents": return UIDocumentPickerViewController(forOpeningContentTypes: [.item])
        case "safari": return SFSafariViewController(url: URL(string: "https://example.com/")!)
        case "contacts": return CNContactPickerViewController()
        case "store":
            let store = SKStoreProductViewController()
            store.loadProduct(withParameters: [SKStoreProductParameterITunesItemIdentifier: 284882215]) { loaded, error in
                self.note["storeLoaded"] = loaded
                self.note["storeError"] = error.map { "\($0)" } ?? ""
            }
            return store
        case "colour": return UIColorPickerViewController()
        default: return nil
        }
    }

    func show(_ name: String, from root: UIViewController) {
        guard let shown = view(name) else { return save(["name": name, "state": "no such view"]) }
        root.present(shown, animated: false) {
            self.note["presentCompleted"] = true
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) {
            var classes = Set<String>()
            var remote: [[String: Any]] = []
            func walk(_ view: UIView) {
                let kind = NSStringFromClass(type(of: view))
                classes.insert(kind)
                if kind.contains("RemoteView") { remote.append(["class": kind, "width": view.bounds.width, "height": view.bounds.height]) }
                view.subviews.forEach(walk)
            }
            if let presented = root.presentedViewController { walk(presented.view) }
            var state: [String: Any] = ["name": name, "state": "looked", "presented": root.presentedViewController.map { NSStringFromClass(type(of: $0)) } ?? "nothing",
                                        "remoteViews": remote, "classes": classes.sorted().prefix(40).joined(separator: " ")]
            state.merge(self.note) { first, _ in first }
            self.save(state)
        }
    }

    func save(_ state: [String: Any]) {
        guard let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first,
              let data = try? JSONSerialization.data(withJSONObject: state, options: [.prettyPrinted, .sortedKeys]) else { return }
        try? data.write(to: folder.appendingPathComponent("state.json"), options: .atomic)
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        guard let windowScene = scene as? UIWindowScene else { return }
        let root = UIViewController()
        root.view.backgroundColor = .systemBackground
        let window = UIWindow(windowScene: windowScene)
        window.rootViewController = root
        window.makeKeyAndVisible()
        self.window = window
        let name = UserDefaults.standard.string(forKey: "autoShow") ?? ""
        Shower.shared.save(["name": name, "state": "launched"])
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { Shower.shared.show(name, from: root) }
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
