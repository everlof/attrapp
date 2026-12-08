import Social
import UIKit

// The share extension: the system's own compose sheet, whose Post reads the keychain group the app wrote into and says
// what it got in the app group.
final class ShareViewController: SLComposeServiceViewController {
    override func isContentValid() -> Bool { true }

    override func didSelectPost() {
        let (status, value) = Probe.load(account: "shared", shared: true)
        Probe.note("share", "posted \(contentText ?? ""); keychain \(status) \(value ?? "nil")")
        extensionContext?.completeRequest(returningItems: [], completionHandler: nil)
    }

    override func configurationItems() -> [Any]! { [] }
}
