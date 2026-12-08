import XCTest

// The keychain across a relaunch, the share extension picked in the share sheet, and a pushed notification. The push is
// sent by the Mac when the app asks for it (xctest_device.py --extensions).
final class ExtProbeUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func becomes(_ element: XCUIElement, _ format: String, within seconds: TimeInterval) -> Bool {
        XCTWaiter.wait(for: [expectation(for: NSPredicate(format: format), evaluatedWith: element)], timeout: seconds) == .completed
    }

    func testTheKeychainAcrossARelaunch() {
        let value = UUID().uuidString
        let app = XCUIApplication()
        app.launchArguments = ["-keychain-write", value]
        app.launch()
        let keychain = app.staticTexts["keychain"]
        XCTAssertTrue(becomes(keychain, "label == 'keychain: wrote 0'", within: 15), keychain.label)
        app.terminate()
        app.launchArguments = ["-keychain-read"]
        app.launch()
        XCTAssertTrue(becomes(keychain, "label == 'keychain: read 0 \(value)'", within: 15), keychain.label)
    }

    func testTheShareExtension() {
        let value = UUID().uuidString
        let app = XCUIApplication()
        app.launchArguments = ["-keychain-share", value, "-reset-notes"]
        app.launch()
        XCTAssertTrue(becomes(app.staticTexts["keychain"], "label == 'keychain: shared 0'", within: 15), app.staticTexts["keychain"].label)
        app.buttons["share"].tap()
        // The share sheet names an app's share extension after the app ("ExtProbe"), not after the extension.
        let named = NSPredicate(format: "label == 'ExtProbe'")
        let choice = app.descendants(matching: .any).matching(named).firstMatch
        XCTAssertTrue(choice.waitForExistence(timeout: 20), "the share sheet shows no ExtProbe")
        var swipes = 0
        while !choice.isHittable && swipes < 6 {
            app.collectionViews.firstMatch.swipeLeft()
            swipes += 1
        }
        choice.tap()
        let post = app.buttons["Post"]
        XCTAssertTrue(post.waitForExistence(timeout: 20), "the extension's sheet did not come")
        post.tap()
        let share = app.staticTexts["share"]
        XCTAssertTrue(becomes(share, "label BEGINSWITH 'share: posted' AND label ENDSWITH 'keychain 0 \(value)'", within: 20), share.label)
    }

    // The app's action extension, in the share sheet's list of actions under its own name.
    func testTheActionExtension() {
        let value = UUID().uuidString
        let app = XCUIApplication()
        app.launchArguments = ["-keychain-share", value, "-reset-notes"]
        app.launch()
        XCTAssertTrue(becomes(app.staticTexts["keychain"], "label == 'keychain: shared 0'", within: 15), app.staticTexts["keychain"].label)
        app.buttons["share"].tap()
        let choice = app.descendants(matching: .any).matching(NSPredicate(format: "label == 'ExtProbe Action'")).firstMatch
        XCTAssertTrue(choice.waitForExistence(timeout: 20), "the share sheet lists no ExtProbe Action")
        var swipes = 0
        while !choice.isHittable && swipes < 6 {
            app.swipeUp()
            swipes += 1
        }
        choice.tap()
        let done = app.buttons["Done"]
        XCTAssertTrue(done.waitForExistence(timeout: 20), "the action's view did not come")
        done.tap()
        let action = app.staticTexts["action"]
        XCTAssertTrue(becomes(action, "label == 'action: ran; keychain 0 \(value)'", within: 20), action.label)
    }

    // `simctl push` hands the payload to the device's CoreSimulatorBridge, which adds it as a notification request for
    // the app (addNotificationRequest:) and never asks a notification service extension, in a whole Simulator too
    // (extprobe-slim-1). So the notification arrives with the title it was sent with, and the extension stays unasked.
    func testAPushFromSimctlArrivesWithoutTheServiceExtension() {
        let app = XCUIApplication()
        app.launchArguments = ["-keychain-share", UUID().uuidString, "-reset-notes"]
        app.launch()
        app.buttons["ask notifications"].tap()
        // A whole Simulator at 9 GB showed the question after more than five seconds and answers it only when tapped.
        let allow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Allow"].firstMatch
        if allow.waitForExistence(timeout: 20) { allow.tap() }
        let notifications = app.staticTexts["notifications"]
        XCTAssertTrue(becomes(notifications, "label == 'notifications: granted'", within: 20), notifications.label)
        app.buttons["push now"].tap()
        let presented = app.staticTexts["presented"]
        XCTAssertTrue(becomes(presented, "label == 'presented: Sent by the lab'", within: 60), presented.label)
        XCTAssertEqual(app.staticTexts["service"].label, "service: none", "the service extension was asked after all")
    }
}
