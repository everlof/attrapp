import XCTest

// Only what the app says of itself. Without attrapp's audio library the app does not listen, so this never reaches a
// microphone; with the library in the device's folder of libraries it says so and listens to what is set.
final class EarsUITests: XCTestCase {
    func testTheAppSaysWhetherItListens() {
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(app.staticTexts["status"].waitForExistence(timeout: 30))
    }

    // With the library in and a tone of 440 Hz set to be heard (`attrapp audio DEVICE hear tone 440`), the app hears it
    // each of its three ways. Its question for the microphone is answered by the device, as a user who allows it would.
    func testTheAppHearsTheToneSetFromTheMac() {
        let app = XCUIApplication()
        app.launch()
        let status = app.staticTexts["status"]
        let heard = expectation(for: NSPredicate(format: "label BEGINSWITH 'heard'"), evaluatedWith: status)
        wait(for: [heard], timeout: 90)
        let lines = app.staticTexts["heard"].label.split(separator: "\n")
        XCTAssertEqual(lines.count, 3, "\(lines)")
        for line in lines {
            // "engine: 440.1 Hz, -12.0 dB"
            let hertz = line.split(separator: ":").last?.split(separator: " ").first.flatMap { Double($0) }
            XCTAssertEqual(hertz ?? 0, 440, accuracy: 5, String(line))
        }
    }
}
