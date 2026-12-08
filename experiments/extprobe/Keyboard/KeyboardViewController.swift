import UIKit

// A custom keyboard with one key. The run lists whether the system knows it (pluginkit); turning it on is a step in
// Settings that no test here takes.
final class KeyboardViewController: UIInputViewController {
    override func viewDidLoad() {
        super.viewDidLoad()
        let key = UIButton(type: .system)
        key.setTitle("probe", for: .normal)
        key.addTarget(self, action: #selector(type), for: .touchUpInside)
        key.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(key)
        NSLayoutConstraint.activate([key.centerXAnchor.constraint(equalTo: view.centerXAnchor),
                                     key.centerYAnchor.constraint(equalTo: view.centerYAnchor)])
    }

    @objc private func type() {
        textDocumentProxy.insertText("probe")
    }
}
