import XCTest

// The page and the web socket started by a tap, as a UI test would start them. The servers are web_device.py's,
// at the addresses the app has as defaults.
final class WebUITests: XCTestCase {
    func testThePageTellsWhatItLoaded() throws {
        let app = XCUIApplication()
        app.launch()
        app.buttons["page"].tap()
        let page = app.buttons["page"]
        let said = NSPredicate(format: "label CONTAINS 'fetch'")
        expectation(for: said, evaluatedWith: page)
        waitForExpectations(timeout: 40)
    }

    func testTheSocketEchoes() throws {
        let app = XCUIApplication()
        app.launch()
        app.buttons["socket"].tap()
        let socket = app.buttons["socket"]
        expectation(for: NSPredicate(format: "label CONTAINS 'echo'"), evaluatedWith: socket)
        waitForExpectations(timeout: 30)
    }
}
