import UserNotifications

// The notification service extension: a pushed notification with mutable-content comes through here before it is
// shown. It changes the title, reads the keychain group the app wrote into, and says that it ran in the app group.
final class NotificationService: UNNotificationServiceExtension {
    private var handler: ((UNNotificationContent) -> Void)?
    private var content: UNMutableNotificationContent?

    override func didReceive(_ request: UNNotificationRequest, withContentHandler contentHandler: @escaping (UNNotificationContent) -> Void) {
        handler = contentHandler
        let changed = (request.content.mutableCopy() as? UNMutableNotificationContent) ?? UNMutableNotificationContent()
        content = changed
        let (status, value) = Probe.load(account: "shared", shared: true)
        changed.title = "Changed by the extension"
        Probe.note("service", "ran; keychain \(status) \(value ?? "nil")")
        contentHandler(changed)
    }

    override func serviceExtensionTimeWillExpire() {
        if let handler, let content { handler(content) }
    }
}
