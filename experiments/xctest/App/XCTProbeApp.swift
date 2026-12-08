import SwiftUI

// What a UI test needs to find: a number that a button counts up, and a field whose text is shown beside it.
@main
struct XCTProbeApp: App {
    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}

struct ContentView: View {
    @State private var count = 0
    @State private var typed = ""

    var body: some View {
        VStack(spacing: 24) {
            Text("XCTProbe").font(.largeTitle)
            Text("\(count)")
                .font(.system(size: 64, weight: .bold))
                .accessibilityIdentifier("counter")
            Button("Increment") { count += 1 }
                .buttonStyle(.borderedProminent)
                .accessibilityIdentifier("increment")
            TextField("Type here", text: $typed)
                .textFieldStyle(.roundedBorder)
                .autocorrectionDisabled()
                .textInputAutocapitalization(.never)
                .accessibilityIdentifier("field")
                .padding(.horizontal, 32)
            Text(typed.isEmpty ? "nothing typed" : typed)
                .accessibilityIdentifier("echo")
        }
    }
}
