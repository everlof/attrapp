import XCTest

// What an app's UI test sees of its room: disk_device.py puts the app's data container on a small volume of its own,
// full or with some bytes left, before the test runs, and says what to expect in ROOM_EXPECT (through xcodebuild as
// TEST_RUNNER_ROOM_EXPECT): "full", "room" or nothing at all, which expects only that every way of asking answers.
final class RoomUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func wait(for element: XCUIElement, _ format: String, _ argument: String, timeout: TimeInterval = 30) -> Bool {
        XCTWaiter.wait(for: [expectation(for: NSPredicate(format: format, argument), evaluatedWith: element)], timeout: timeout) == .completed
    }

    func testShowsTheRoomAndWhatSavingGets() {
        let environment = ProcessInfo.processInfo.environment
        let app = XCUIApplication()
        app.launchArguments = ["-write", environment["ROOM_WRITE"] ?? "1048576"]
        app.launch()
        for name in ["statfs", "attributes", "available", "important", "opportunistic", "total"] {
            XCTAssertTrue(wait(for: app.staticTexts[name], "label MATCHES %@", "^\(name): [0-9].*"), "the app says \(app.staticTexts[name].label)")
        }
        app.buttons["write"].tap()
        let data = app.staticTexts["data"]
        XCTAssertTrue(wait(for: data, "NOT (label ENDSWITH %@)", "…"), "the app says \(data.label)")
        switch environment["ROOM_EXPECT"] {
        case "full":
            // Foundation's NSFileWriteOutOfSpaceError, with ENOSPC under it; SQLite cannot even make its file
            // (SQLITE_CANTOPEN) or has no room for the row (SQLITE_FULL).
            XCTAssertTrue(data.label.contains("NSCocoaErrorDomain 640"), "the app says \(data.label)")
            let sqlite = app.staticTexts["sqlite"].label
            XCTAssertTrue(sqlite.hasSuffix("(13)") || sqlite.hasSuffix("(14)"), "the app says \(sqlite)")
        case "room":
            XCTAssertTrue(data.label.hasSuffix(": ok"), "the app says \(data.label)")
        default:
            break
        }
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.lifetime = .keepAlways
        add(shot)
    }
}
