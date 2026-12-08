import Security
import XCTest

// The keychain inside the app, whose process the unit tests run in: an item written, read, changed and deleted, in the
// app's default access group and in the group it shares with its extensions, and the app group's folder.
final class KeychainTests: XCTestCase {
    func testWritingReadingChangingAndDeleting() {
        let account = "unit-\(UUID().uuidString)"
        XCTAssertEqual(Probe.store("first", account: account, shared: false), errSecSuccess, "add")
        XCTAssertEqual(Probe.load(account: account, shared: false).value, "first")
        XCTAssertEqual(Probe.store("second", account: account, shared: false), errSecSuccess, "update")
        XCTAssertEqual(Probe.load(account: account, shared: false).value, "second")
        XCTAssertEqual(Probe.remove(account: account, shared: false), errSecSuccess, "delete")
        XCTAssertEqual(Probe.load(account: account, shared: false).status, errSecItemNotFound, "gone")
    }

    func testTheGroupSharedWithTheExtensions() {
        let account = "unit-shared-\(UUID().uuidString)"
        XCTAssertEqual(Probe.store("shared", account: account, shared: true), errSecSuccess, "add in \(Probe.keychainGroup)")
        let (status, group) = Probe.group(account: account, shared: true)
        XCTAssertEqual(status, errSecSuccess)
        XCTAssertEqual(group, Probe.keychainGroup)
        XCTAssertEqual(Probe.remove(account: account, shared: true), errSecSuccess)
    }

    // Which group an item goes into when the app names none: printed, for comparing the two kinds of device.
    func testTheDefaultGroup() {
        let account = "unit-default-\(UUID().uuidString)"
        XCTAssertEqual(Probe.store("default", account: account, shared: false), errSecSuccess)
        let (status, group) = Probe.group(account: account, shared: false)
        print("KEYCHAIN DEFAULT GROUP", status, group ?? "nil")
        XCTAssertEqual(status, errSecSuccess)
        XCTAssertNotNil(group)
        Probe.remove(account: account, shared: false)
    }

    func testTheAppGroupFolder() throws {
        let folder = try XCTUnwrap(Probe.folder, "no container for \(Probe.group)")
        print("APP GROUP FOLDER", folder.path)
        Probe.note("unit", "written")
        XCTAssertEqual(Probe.read("unit"), "written")
        Probe.forget(["unit"])
    }
}
