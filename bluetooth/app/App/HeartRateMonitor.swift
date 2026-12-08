import CoreBluetooth
import Foundation

// The numbers a heart-rate strap uses, the Bluetooth SIG's: the Heart Rate and Battery services, the measurement
// it notifies, where it sits, the control point that resets the energy it has counted, and the battery level.
enum GATT {
    static let heartRate = CBUUID(string: "180D")
    static let battery = CBUUID(string: "180F")
    static let measurement = CBUUID(string: "2A37")
    static let sensorLocation = CBUUID(string: "2A38")
    static let controlPoint = CBUUID(string: "2A39")
    static let batteryLevel = CBUUID(string: "2A19")
}

// A Heart Rate Measurement: a byte of flags, then the rate in one byte, or in two (little-endian) when bit 0 is set.
struct HeartRateMeasurement: Equatable {
    let beatsPerMinute: Int

    init?(_ data: Data) {
        let bytes = [UInt8](data)
        guard let flags = bytes.first else { return nil }
        if flags & 0x01 == 0 {
            guard bytes.count >= 2 else { return nil }
            beatsPerMinute = Int(bytes[1])
        } else {
            guard bytes.count >= 3 else { return nil }
            beatsPerMinute = Int(bytes[1]) | Int(bytes[2]) << 8
        }
    }
}

enum SensorLocation {
    static func name(_ data: Data) -> String {
        let names = ["Other", "Chest", "Wrist", "Finger", "Hand", "Ear lobe", "Foot"]
        guard let byte = data.first, Int(byte) < names.count else { return "Unknown" }
        return names[Int(byte)]
    }
}

struct FoundStrap: Identifiable, Equatable {
    let id: UUID
    let name: String
    let rssi: Int
}

// Finds a heart-rate strap, connects to the first one it finds and follows its heart rate, as such apps do.
final class HeartRateMonitor: NSObject, ObservableObject, CBCentralManagerDelegate, CBPeripheralDelegate {
    @Published private(set) var bluetooth = "Bluetooth is starting"
    @Published private(set) var found: [FoundStrap] = []
    @Published private(set) var connected: String?
    @Published private(set) var beatsPerMinute: Int?
    @Published private(set) var location: String?
    @Published private(set) var battery: Int?
    @Published private(set) var canReset = false
    @Published private(set) var resetStatus: String?

    private var central: CBCentralManager!
    private var strap: CBPeripheral?
    private var controlPoint: CBCharacteristic?

    override init() {
        super.init()
        central = CBCentralManager(delegate: self, queue: nil)
    }

    func resetEnergy() {
        guard let strap, let controlPoint else { return }
        resetStatus = "Resetting"
        strap.writeValue(Data([0x01]), for: controlPoint, type: .withResponse)
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        switch central.state {
        case .poweredOn:
            bluetooth = "Bluetooth is on"
            central.scanForPeripherals(withServices: [GATT.heartRate])
        case .poweredOff: bluetooth = "Bluetooth is off"
        case .unauthorized: bluetooth = "Bluetooth is not allowed"
        case .unsupported: bluetooth = "Bluetooth is not supported here"
        case .resetting: bluetooth = "Bluetooth is resetting"
        default: bluetooth = "Bluetooth is starting"
        }
    }

    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral,
                        advertisementData: [String: Any], rssi RSSI: NSNumber) {
        let name = peripheral.name ?? advertisementData[CBAdvertisementDataLocalNameKey] as? String ?? "A strap"
        if !found.contains(where: { $0.id == peripheral.identifier }) {
            found.append(FoundStrap(id: peripheral.identifier, name: name, rssi: RSSI.intValue))
        }
        guard strap == nil else { return }
        strap = peripheral
        central.stopScan()
        central.connect(peripheral)
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        connected = peripheral.name ?? "A strap"
        peripheral.delegate = self
        peripheral.discoverServices([GATT.heartRate, GATT.battery])
    }

    func centralManager(_ central: CBCentralManager, didFailToConnect peripheral: CBPeripheral, error: Error?) {
        strap = nil
        central.scanForPeripherals(withServices: [GATT.heartRate])
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?) {
        strap = nil
        connected = nil
        beatsPerMinute = nil
        canReset = false
        if central.state == .poweredOn {
            central.scanForPeripherals(withServices: [GATT.heartRate])
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        for service in peripheral.services ?? [] {
            peripheral.discoverCharacteristics(nil, for: service)
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?) {
        for characteristic in service.characteristics ?? [] {
            switch characteristic.uuid {
            case GATT.measurement: peripheral.setNotifyValue(true, for: characteristic)
            case GATT.sensorLocation, GATT.batteryLevel: peripheral.readValue(for: characteristic)
            case GATT.controlPoint:
                controlPoint = characteristic
                canReset = true
            default: break
            }
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic, error: Error?) {
        guard error == nil, let value = characteristic.value else { return }
        switch characteristic.uuid {
        case GATT.measurement: beatsPerMinute = HeartRateMeasurement(value)?.beatsPerMinute
        case GATT.sensorLocation: location = SensorLocation.name(value)
        case GATT.batteryLevel: battery = value.first.map(Int.init)
        default: break
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didWriteValueFor characteristic: CBCharacteristic, error: Error?) {
        if characteristic.uuid == GATT.controlPoint {
            resetStatus = error == nil ? "Energy reset" : "Reset failed"
        }
    }
}
