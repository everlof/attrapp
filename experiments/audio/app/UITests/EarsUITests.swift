import XCTest

// Only what the app says of itself. Without attrapp's audio library the app does not listen, so this never reaches a
// microphone; with the library in the device's folder of libraries it says so and listens to what is set.
final class EarsUITests: XCTestCase {
    func testTheAppSaysWhetherItListens() {
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(app.staticTexts["status"].waitForExistence(timeout: 30))
    }
}
