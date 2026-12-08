import SwiftUI
import UIKit

private let fixture = ProcessInfo.processInfo.environment["VISUAL_PROBE_CASE"] ?? "uikit"

final class StandardControls: UITableViewController {
    private let names = ["Text and symbols", "Buttons", "Values"]
    init() { super.init(style: .insetGrouped) }
    required init?(coder: NSCoder) { fatalError("No storyboard") }
    override func viewDidLoad() {
        super.viewDidLoad()
        title = "UIKit controls"
        navigationController?.navigationBar.prefersLargeTitles = true
        navigationItem.rightBarButtonItem = UIBarButtonItem(systemItem: .add)
        tableView.accessibilityIdentifier = "system-controls"
    }
    override func numberOfSections(in tableView: UITableView) -> Int { 3 }
    override func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int { 3 }
    override func tableView(_ tableView: UITableView, titleForHeaderInSection section: Int) -> String? { names[section] }
    override func tableView(_ tableView: UITableView, heightForRowAt indexPath: IndexPath) -> CGFloat { 62 }
    override func tableView(_ tableView: UITableView, cellForRowAt path: IndexPath) -> UITableViewCell {
        let cell = UITableViewCell(style: .subtitle, reuseIdentifier: nil)
        cell.accessibilityIdentifier = "uikit-row-\(path.section)-\(path.row)"
        if path.section == 0 {
            var content = cell.defaultContentConfiguration()
            content.text = ["Standard body text", "Secondary description", "Disclosure row"][path.row]
            content.secondaryText = path.row == 1 ? "Apple system typography" : nil
            content.image = UIImage(systemName: ["star", "text.alignleft", "folder"][path.row])
            cell.contentConfiguration = content
            cell.accessoryType = path.row == 2 ? .disclosureIndicator : .none
        } else {
            let control: UIView
            switch (path.section, path.row) {
            case (1, 0):
                let button = UIButton(configuration: .filled())
                button.setTitle("Filled button", for: .normal)
                control = button
            case (1, 1):
                let button = UIButton(configuration: .tinted())
                button.setTitle("Tinted button", for: .normal)
                control = button
            case (1, 2):
                let segments = UISegmentedControl(items: ["One", "Two", "Three"])
                segments.selectedSegmentIndex = 1
                control = segments
            case (2, 0):
                let toggle = UISwitch()
                toggle.isOn = true
                control = toggle
            case (2, 1):
                let slider = UISlider()
                slider.value = 0.4
                control = slider
            default:
                let progress = UIProgressView(progressViewStyle: .default)
                progress.progress = 0.65
                control = progress
            }
            control.accessibilityIdentifier = "uikit-control-\(path.section)-\(path.row)"
            control.translatesAutoresizingMaskIntoConstraints = false
            cell.contentView.addSubview(control)
            NSLayoutConstraint.activate([
                control.leadingAnchor.constraint(equalTo: cell.contentView.layoutMarginsGuide.leadingAnchor),
                control.trailingAnchor.constraint(lessThanOrEqualTo: cell.contentView.layoutMarginsGuide.trailingAnchor),
                control.centerYAnchor.constraint(equalTo: cell.contentView.centerYAnchor),
            ])
            if control is UISlider || control is UISegmentedControl || control is UIProgressView {
                control.trailingAnchor.constraint(equalTo: cell.contentView.layoutMarginsGuide.trailingAnchor).isActive = true
            }
        }
        return cell
    }
}

struct UIKitControls: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> UINavigationController {
        UINavigationController(rootViewController: StandardControls())
    }
    func updateUIViewController(_ controller: UINavigationController, context: Context) {}
}

struct SwiftUIControls: View {
    @State private var enabled = true
    @State private var slider = 0.4
    @State private var count = 2
    @State private var choice = 1
    @State private var text = "Sample text"
    var body: some View {
        Form {
            Section("Typography") {
                Label("System label", systemImage: "star")
                Text("Secondary text").foregroundStyle(.secondary)
                Text("Footnote text").font(.footnote)
            }
            Section("Controls") {
                Toggle("Notifications", isOn: $enabled)
                Slider(value: $slider)
                Stepper("Count: \(count)", value: $count)
                Picker("Selection", selection: $choice) {
                    Text("One").tag(0)
                    Text("Two").tag(1)
                    Text("Three").tag(2)
                }
                TextField("Name", text: $text)
            }
            Section("Actions") {
                Button("Standard action") {}
                Button("Destructive action", role: .destructive) {}
            }
        }
        .navigationTitle("SwiftUI controls")
        .toolbar { ToolbarItem(placement: .topBarTrailing) { Button("Add", systemImage: "plus") {} } }
    }
}

private let late = ProcessInfo.processInfo.environment["LATE_PROBE_CASE"] ?? "all"
struct LateContent: View {
    @State private var enabled = true
    @State private var slider = 0.4
    @State private var count = 2
    @State private var choice = 1
    @State private var text = "Sample text"
    var body: some View {
        Form {
            Section("Late") {
                if late == "all" || late == "toggle" { Toggle("Notifications", isOn: $enabled) }
                if late == "all" || late == "slider" { Slider(value: $slider) }
                if late == "all" || late == "stepper" { Stepper("Count: \(count)", value: $count) }
                if late == "all" || late == "picker" {
                    Picker("Selection", selection: $choice) { Text("One").tag(0); Text("Two").tag(1) }
                }
                if late == "all" || late == "textfield" { TextField("Name", text: $text) }
                if late == "all" || late == "button" { Button("Standard action") {} }
                if late == "text" { Text("Only text") }
            }
        }
    }
}

struct SystemGallery: View {
    @State private var sheet = false
    @State private var alert = false
    var body: some View {
        Group {
            if fixture == "uikit" { UIKitControls() }
            else {
                NavigationStack {
                    if fixture == "swiftui" { SwiftUIControls() }
                    else {
                        List {
                            Text("Standard system presentations")
                            Button("Open sheet") { sheet = true }
                            Button("Show alert") { alert = true }
                            Label("Underlying content", systemImage: "doc.text")
                        }
                        .navigationTitle("Presentations")
                    }
                }
            }
        }
        .sheet(isPresented: $sheet) {
            NavigationStack {
                LateContent()
                .navigationTitle("Sheet title")
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { sheet = false } } }
            }
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
        }
        .alert("Standard alert", isPresented: $alert) {
            Button("Cancel", role: .cancel) {}
            Button("Delete", role: .destructive) {}
        } message: { Text("A system message with two actions.") }
        .task {
            // Give both runtimes time to install the viewport before presenting.
            try? await Task.sleep(for: .seconds(6))
            if fixture == "sheet" { sheet = true }
            if fixture == "alert" { alert = true }
        }
    }
}

@main
struct VisualProbe: App {
    var body: some Scene { WindowGroup { SystemGallery() } }
}
