import XCTest

// What an app's UI tests ask of the system: an answer to a permission question, SpringBoard's own alert, the home
// button, and another app. Each is written the way such tests are commonly written.
final class SystemProbeUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    // The question answered by an interruption monitor, which XCTest calls when an alert stands in the way.
    func testAllowingWithAMonitor() {
        let app = XCUIApplication()
        app.resetAuthorizationStatus(for: .photos)
        addUIInterruptionMonitor(withDescription: "the photo question") { alert in
            // iOS 27's alert holds two elements of each title; the first is the button.
            for title in ["Allow Full Access", "Allow"] where alert.buttons[title].firstMatch.exists {
                alert.buttons[title].firstMatch.tap()
                return true
            }
            return false
        }
        app.launch()
        app.buttons["ask"].tap()
        app.tap()                                    // an interaction, so that XCTest looks for an alert
        let told = app.staticTexts["photos"]
        XCTAssertTrue(NSPredicate(format: "label == 'photos: granted'").evaluate(with: told) ||
                      XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == 'photos: granted'"), evaluatedWith: told)], timeout: 20) == .completed,
                      "the app was told \(told.label)")
    }

    // The question answered by tapping SpringBoard's alert itself.
    func testAllowingThroughSpringBoard() {
        let app = XCUIApplication()
        app.resetAuthorizationStatus(for: .photos)
        app.launch()
        app.buttons["ask"].tap()
        let allow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Allow Full Access"].firstMatch
        XCTAssertTrue(allow.waitForExistence(timeout: 15), "SpringBoard showed no button to allow")
        allow.tap()
        let told = app.staticTexts["photos"]
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == 'photos: granted'"), evaluatedWith: told)], timeout: 20), .completed,
                       "the app was told \(told.label)")
    }

    // Contacts, which iOS asks in two steps: SpringBoard's alert, "Continue", then ContactsUI's own prompt over the app, a
    // remote alert of its own process, where "Share All" gives the app every contact.
    func testSharingAllContacts() {
        let app = XCUIApplication()
        app.resetAuthorizationStatus(for: .contacts)
        app.launch()
        app.buttons["ask contacts"].tap()
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let proceed = springboard.buttons["Continue"].firstMatch
        XCTAssertTrue(proceed.waitForExistence(timeout: 15), "SpringBoard showed no button to continue")
        proceed.tap()
        let shareAll = NSPredicate(format: "label BEGINSWITH 'Share All'")
        let prompt = XCUIApplication(bundleIdentifier: "com.apple.ContactsUI.LimitedAccessPromptView")
        let inSpringBoard = springboard.buttons.matching(shareAll).firstMatch, inPrompt = prompt.buttons.matching(shareAll).firstMatch
        let deadline = Date().addingTimeInterval(15)
        while Date() < deadline && !inSpringBoard.exists && !inPrompt.exists { Thread.sleep(forTimeInterval: 0.5) }
        let share = inPrompt.exists ? inPrompt : inSpringBoard
        XCTAssertTrue(share.exists, "ContactsUI showed no button to share all contacts")
        print("SHARE ALL FOUND IN", inPrompt.exists ? "the prompt's own process" : "SpringBoard")
        share.tap()
        let told = app.staticTexts["contacts"]
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == 'contacts: granted'"), evaluatedWith: told)], timeout: 20), .completed,
                       "the app was told \(told.label)")
    }

    // Contacts asked for and nothing touched: the almost-empty device answers both steps with allow after a while, as
    // its settings say. A whole Simulator leaves its questions to a tap; there the question is denied and the test
    // skipped.
    func testLeavingContactsToTheDevice() throws {
        let app = XCUIApplication()
        app.resetAuthorizationStatus(for: .contacts)
        app.launch()
        app.buttons["ask contacts"].tap()
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let proceed = springboard.buttons["Continue"].firstMatch
        XCTAssertTrue(proceed.waitForExistence(timeout: 15), "SpringBoard showed no button to continue")
        if XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: proceed)], timeout: 20) != .completed {
            springboard.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Don'")).firstMatch.tap()
            throw XCTSkip("this Simulator leaves its questions to a tap")
        }
        let told = app.staticTexts["contacts"]
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == 'contacts: granted'"), evaluatedWith: told)], timeout: 30), .completed,
                       "the app was told \(told.label)")
    }

    // The home button, and the app brought back.
    func testGoingHomeAndBack() {
        let app = XCUIApplication()
        app.launch()
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 15) || app.wait(for: .runningBackgroundSuspended, timeout: 5),
                      "the app did not go to the background; it is \(app.state.rawValue)")
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 15), "the app did not come back; it is \(app.state.rawValue)")
        // SwiftUI may draw the count after XCTest sees the app in front again (sysprobe-whole-1).
        let life = app.staticTexts["life"]
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == 'backgrounded 1, returned 1'"), evaluatedWith: life)], timeout: 10),
                       .completed, "the app counted \(life.label)")
    }

    // Another app in front, Settings, which sends this one to the background, and this one brought back.
    func testSwitchingToSettingsAndBack() {
        let app = XCUIApplication()
        app.launch()
        let settings = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
        settings.activate()
        XCTAssertTrue(settings.wait(for: .runningForeground, timeout: 30), "Settings did not come to the front; it is \(settings.state.rawValue)")
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 15) || app.wait(for: .runningBackgroundSuspended, timeout: 5),
                      "the app stayed in the foreground under Settings; it is \(app.state.rawValue)")
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 15), "the app did not come back; it is \(app.state.rawValue)")
        let life = app.staticTexts["life"]
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == 'backgrounded 1, returned 1'"), evaluatedWith: life)], timeout: 10),
                       .completed, "the app counted \(life.label)")
    }

    // A notification for an app in the background, shown as a banner; a tap on the banner opens the app with it.
    func testTappingANotificationBanner() {
        let app = XCUIApplication()
        app.launch()
        app.buttons["notify"].tap()
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let allow = springboard.buttons["Allow"].firstMatch
        if allow.waitForExistence(timeout: 5) { allow.tap() }
        let told = app.staticTexts["notification"]
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == 'notification: scheduled'"), evaluatedWith: told)], timeout: 20),
                       .completed, "the app was told \(told.label)")
        XCUIDevice.shared.press(.home)
        let banner = springboard.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'Time to look'")).firstMatch
        XCTAssertTrue(banner.waitForExistence(timeout: 20), "no banner showed")
        banner.tap()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 15), "the app did not come to the front; it is \(app.state.rawValue)")
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == 'notification: opened'"), evaluatedWith: told)], timeout: 15),
                       .completed, "the app was told \(told.label)")
    }

    // A banner that nobody touches goes away by itself after a few seconds; how many is printed, to set beside
    // SpringBoard's.
    func testABannerGoesAwayByItself() {
        let app = XCUIApplication()
        app.launch()
        app.buttons["notify"].tap()
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let allow = springboard.buttons["Allow"].firstMatch
        if allow.waitForExistence(timeout: 5) { allow.tap() }
        let told = app.staticTexts["notification"]
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == 'notification: scheduled'"), evaluatedWith: told)], timeout: 20),
                       .completed, "the app was told \(told.label)")
        XCUIDevice.shared.press(.home)
        let banner = springboard.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'Time to look'")).firstMatch
        XCTAssertTrue(banner.waitForExistence(timeout: 20), "no banner showed")
        let shown = Date()
        // The screen with the banner on it, kept in the result, to set beside SpringBoard's.
        Thread.sleep(forTimeInterval: 1.5)
        let picture = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        picture.name = "banner"
        picture.lifetime = .keepAlways
        add(picture)
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: banner)], timeout: 40), .completed,
                       "the banner stayed")
        print("THE BANNER STAYED \(String(format: "%.1f", Date().timeIntervalSince(shown))) SECONDS")
    }

    // A banner swiped up goes, and the app is not opened.
    func testSwipingABannerAway() {
        let app = XCUIApplication()
        app.launch()
        app.buttons["notify"].tap()
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let allow = springboard.buttons["Allow"].firstMatch
        if allow.waitForExistence(timeout: 5) { allow.tap() }
        let told = app.staticTexts["notification"]
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == 'notification: scheduled'"), evaluatedWith: told)], timeout: 20),
                       .completed, "the app was told \(told.label)")
        XCUIDevice.shared.press(.home)
        let banner = springboard.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'Time to look'")).firstMatch
        XCTAssertTrue(banner.waitForExistence(timeout: 20), "no banner showed")
        let swiped = Date()
        banner.swipeUp()
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "exists == false"), evaluatedWith: banner)], timeout: 5), .completed,
                       "the banner stayed after the swipe")
        print("THE BANNER WENT \(String(format: "%.1f", Date().timeIntervalSince(swiped))) SECONDS AFTER THE SWIPE")
        XCTAssertNotEqual(app.state, .runningForeground, "the swipe opened the app")
    }

    // The app's preferences are the device's own, whichever way it runs: a greeting written beforehand with simctl
    // (SYSTEMPROBE_GREETING says which, as TEST_RUNNER_SYSTEMPROBE_GREETING to xcodebuild) is the app's here, and
    // what it writes when "Mark" is tapped is there after the test. Skipped without one.
    func testTheDataIsTheDevicesOwn() throws {
        guard let expected = ProcessInfo.processInfo.environment["SYSTEMPROBE_GREETING"] else {
            throw XCTSkip("no greeting was written beforehand")
        }
        let app = XCUIApplication()
        app.launch()
        XCTAssertEqual(app.staticTexts["greeting"].label, "greeting: \(expected)")
        app.buttons["mark"].tap()
    }

    // A URL that starts the app: it is handed to the app as it comes up, as on an iPhone.
    func testOpeningAURLThatStartsTheApp() {
        let app = XCUIApplication()
        app.terminate()
        XCUIDevice.shared.system.open(URL(string: "systemprobe://started")!)
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 30), "the app did not start; it is \(app.state.rawValue)")
        let url = app.staticTexts["url"]
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label == 'url: systemprobe://started'"), evaluatedWith: url)], timeout: 15),
                       .completed, "the app was handed \(url.label)")
    }

    // Contacts chosen one by one: once the prompt is touched, nobody answers in its place, however long the choosing takes.
    func testChoosingContactsIsLeftToWhoeverChooses() {
        let app = XCUIApplication()
        app.resetAuthorizationStatus(for: .contacts)
        app.launch()
        app.buttons["ask contacts"].tap()
        let proceed = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Continue"].firstMatch
        XCTAssertTrue(proceed.waitForExistence(timeout: 15), "SpringBoard showed no button to continue")
        proceed.tap()
        let prompt = XCUIApplication(bundleIdentifier: "com.apple.ContactsUI.LimitedAccessPromptView")
        let select = prompt.buttons["Select Contacts"].firstMatch
        XCTAssertTrue(select.waitForExistence(timeout: 15), "ContactsUI showed no button to select contacts")
        select.tap()
        Thread.sleep(forTimeInterval: 15)
        XCTAssertEqual(app.staticTexts["contacts"].label, "contacts: asked", "the question was answered while contacts were being chosen")
        prompt.terminate()                           // ends the choosing, and the question with it
    }
}
