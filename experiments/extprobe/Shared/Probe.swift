import Foundation
import Security

// What the app, its extensions and the tests share: the app group, where each part writes what it found as a file of
// its own for the app and the Mac to read, and the keychain, a generic password for an account, in the app's default
// access group or in the group it shares with its extensions.
enum Probe {
    static let group = "group.dev.scratch.simulacrum.extprobe"
    static let keychainGroup = "dev.scratch.simulacrum.extprobe.shared"
    static let service = "extprobe"

    static var folder: URL? { FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group) }

    static func note(_ name: String, _ text: String) {
        guard let folder else { return }
        try? text.write(to: folder.appendingPathComponent(name + ".txt"), atomically: true, encoding: .utf8)
    }

    static func read(_ name: String) -> String? {
        guard let folder else { return nil }
        return try? String(contentsOf: folder.appendingPathComponent(name + ".txt"), encoding: .utf8)
    }

    static func forget(_ names: [String]) {
        guard let folder else { return }
        for name in names { try? FileManager.default.removeItem(at: folder.appendingPathComponent(name + ".txt")) }
    }

    static func query(_ account: String, shared: Bool) -> [String: Any] {
        var query: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                    kSecAttrAccount as String: account]
        if shared { query[kSecAttrAccessGroup as String] = keychainGroup }
        return query
    }

    /// Changes the item if it is there and adds it if not: the status of whichever was done.
    @discardableResult
    static func store(_ value: String, account: String, shared: Bool) -> OSStatus {
        let query = query(account, shared: shared)
        let data = Data(value.utf8)
        let changed = SecItemUpdate(query as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if changed != errSecItemNotFound { return changed }
        var item = query
        item[kSecValueData as String] = data
        item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        return SecItemAdd(item as CFDictionary, nil)
    }

    static func load(account: String, shared: Bool) -> (status: OSStatus, value: String?) {
        var query = query(account, shared: shared)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        return (status, (result as? Data).flatMap { String(data: $0, encoding: .utf8) })
    }

    /// The access group the item is in, as the keychain says.
    static func group(account: String, shared: Bool) -> (status: OSStatus, group: String?) {
        var query = query(account, shared: shared)
        query[kSecReturnAttributes as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        return (status, (result as? [String: Any])?[kSecAttrAccessGroup as String] as? String)
    }

    @discardableResult
    static func remove(account: String, shared: Bool) -> OSStatus {
        SecItemDelete(query(account, shared: shared) as CFDictionary)
    }
}
