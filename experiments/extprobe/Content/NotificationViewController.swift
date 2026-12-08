import UIKit
import UserNotifications
import UserNotificationsUI

// A notification content extension, for notifications of the category "probe": its view is what a long press on such
// a notification shows. The run lists whether the system knows it (pluginkit).
final class NotificationViewController: UIViewController, UNNotificationContentExtension {
    private let label = UILabel()

    override func viewDidLoad() {
        super.viewDidLoad()
        label.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(label)
        NSLayoutConstraint.activate([label.centerXAnchor.constraint(equalTo: view.centerXAnchor),
                                     label.centerYAnchor.constraint(equalTo: view.centerYAnchor)])
    }

    func didReceive(_ notification: UNNotification) {
        label.text = notification.request.content.body
        Probe.note("content", "shown")
    }
}
