import XCTest

// What an app's UI test sees of its network: network_device.py serves JSON on the Mac, over http and over https with a
// certificate the app pins, and passes where they are as launch arguments through the environment.
final class FetchUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func wait(for element: XCUIElement, prefix: String, timeout: TimeInterval = 30) -> Bool {
        XCTWaiter.wait(for: [expectation(for: NSPredicate(format: "label BEGINSWITH %@", prefix), evaluatedWith: element)], timeout: timeout) == .completed
    }

    func testFetchesAllThree() {
        let app = XCUIApplication()
        let environment = ProcessInfo.processInfo.environment
        app.launchArguments = ["-base", environment["FETCH_BASE"] ?? "http://127.0.0.1:5830",
                               "-tls", environment["FETCH_TLS"] ?? "https://127.0.0.1:5831",
                               "-pin", environment["FETCH_PIN"] ?? ""]
        app.launch()
        XCTAssertTrue(wait(for: app.staticTexts["plain"], prefix: "plain: 200"), "the app says \(app.staticTexts["plain"].label)")
        XCTAssertTrue(wait(for: app.staticTexts["post"], prefix: "post: 200 total 3"), "the app says \(app.staticTexts["post"].label)")
        XCTAssertTrue(wait(for: app.staticTexts["pinned"], prefix: "pinned: 200"), "the app says \(app.staticTexts["pinned"].label)")
    }

    // The network as a fixture (network_device.py `tests`): no server runs, and each of the app's requests is answered
    // from a recording that is played back in the device, twice. XCTest opens the app, so attrapp's network library is
    // in it only because the device's home-screen process put it there.
    func testIsAnsweredFromARecording() {
        let app = XCUIApplication()
        app.launch()
        for round in 1...2 {
            XCTAssertTrue(wait(for: app.staticTexts["plain"], prefix: "plain: 200 hello from the Mac"), "round \(round): \(app.staticTexts["plain"].label)")
            XCTAssertTrue(wait(for: app.staticTexts["post"], prefix: "post: 200 total 3"), "round \(round): \(app.staticTexts["post"].label)")
            XCTAssertTrue(wait(for: app.staticTexts["pinned"], prefix: "pinned: 200 only for the pinned app"), "round \(round): \(app.staticTexts["pinned"].label)")
            if round == 1 {
                app.buttons["fetch"].tap()
            }
        }
        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        shot.lifetime = .keepAlways
        add(shot)
    }

    // The app opened as a person opens it, from its icon on the home screen (home_device.py, TODO T56). The home screen
    // goes by SpringBoard's bundle identifier, and its apps are icons, as in a Simulator.
    func testOpensFromTheHomeScreen() {
        let home = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let icon = home.icons["Fetch"]
        XCTAssertTrue(icon.waitForExistence(timeout: 30), "the home screen has no Fetch icon: \(home.debugDescription)")
        icon.tap()
        let app = XCUIApplication()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 30), "Fetch is in state \(app.state.rawValue)")
        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        shot.lifetime = .keepAlways
        add(shot)
    }
}
