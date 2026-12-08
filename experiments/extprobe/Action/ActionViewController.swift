import UIKit

// The action extension: picked in the share sheet's list of actions, it shows a Done button, and on Done reads the
// keychain group the app wrote into and says what it got in the app group.
final class ActionViewController: UIViewController {
    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        let done = UIButton(type: .system)
        done.setTitle("Done", for: .normal)
        done.addTarget(self, action: #selector(finish), for: .touchUpInside)
        done.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(done)
        NSLayoutConstraint.activate([done.centerXAnchor.constraint(equalTo: view.centerXAnchor),
                                     done.centerYAnchor.constraint(equalTo: view.centerYAnchor)])
    }

    @objc private func finish() {
        let (status, value) = Probe.load(account: "shared", shared: true)
        Probe.note("action", "ran; keychain \(status) \(value ?? "nil")")
        extensionContext?.completeRequest(returningItems: nil, completionHandler: nil)
    }
}
