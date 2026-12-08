import XCTest
@testable import Pulse

// The values a strap sends, read the way the Bluetooth SIG's Heart Rate service writes them.
final class PulseTests: XCTestCase {
    func testOneByteRate() {
        XCTAssertEqual(HeartRateMeasurement(Data([0x00, 72]))?.beatsPerMinute, 72)
    }

    func testTwoByteRate() {
        XCTAssertEqual(HeartRateMeasurement(Data([0x01, 0x2C, 0x01]))?.beatsPerMinute, 300)
    }

    func testTooShortIsNoRate() {
        XCTAssertNil(HeartRateMeasurement(Data()))
        XCTAssertNil(HeartRateMeasurement(Data([0x01, 0x2C])))
    }

    func testSensorLocations() {
        XCTAssertEqual(SensorLocation.name(Data([0x01])), "Chest")
        XCTAssertEqual(SensorLocation.name(Data([0x09])), "Unknown")
    }
}
