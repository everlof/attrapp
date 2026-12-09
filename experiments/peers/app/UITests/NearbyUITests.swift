import XCTest

// The fixture's own wiring, in any device: one installation that talks to itself over a socket on 127.0.0.1 says
// hello and gets its answer. Two installations at once need two devices for XCTest (TODO T32), so what passes between
// installations is measured by experiments/peers_device.py, not here.
final class NearbyUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testTalksToItselfOverASocket() {
        let app = XCUIApplication()
        app.launchArguments = ["-name", "Solo", "-mechanisms", "socket", "-listen", "5899", "-connect", "5899", "-extras", "NO"]
        app.launch()
        let line = app.staticTexts["socket"]
        let heard = expectation(for: NSPredicate(format: "label CONTAINS %@", "ack from Solo"), evaluatedWith: line)
        XCTAssertEqual(XCTWaiter.wait(for: [heard], timeout: 60), .completed, "the app says \(line.label)")
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.lifetime = .keepAlways
        add(shot)
    }
}
