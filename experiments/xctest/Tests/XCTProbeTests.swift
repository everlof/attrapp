import UIKit
import XCTest
@testable import XCTProbe

// Runs inside the app: xcodebuild has to install the app, start it and reach the test bundle in it.
final class XCTProbeTests: XCTestCase {
    func testArithmetic() {
        XCTAssertEqual(2 + 2, 4)
    }

    func testTheHostIsTheApp() {
        XCTAssertEqual(Bundle.main.bundleIdentifier, "dev.scratch.simulacrum.xctprobe")
        let screen = UIScreen.main.bounds.size
        print("XCTPROBE screen \(Int(screen.width))x\(Int(screen.height)) at \(UIScreen.main.scale)")
        XCTAssertGreaterThan(screen.height, screen.width)
    }
}
