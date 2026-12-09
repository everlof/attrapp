import CryptoKit
import notify
import SwiftUI

// An app's network written as any is: JSON fetched with async/await from the shared session, JSON posted with a
// completion handler, and JSON fetched over https from a server whose certificate the app pins in its session's
// delegate. Where the servers are and which certificate to trust come as launch arguments (-base, -tls, -pin), from
// network_device.py. What each request came to goes into the labels that the UI test reads, and into a file.
@main
struct FetchApp: App {
    @StateObject private var fetcher = Fetcher()

    var body: some Scene {
        WindowGroup {
            ContentView(fetcher: fetcher)
        }
    }
}

final class Pinner: NSObject, URLSessionDelegate {
    let pin: String

    init(pin: String) {
        self.pin = pin.lowercased()
    }

    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust,
              let leaf = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        let digest = SHA256.hash(data: SecCertificateCopyData(leaf) as Data).map { String(format: "%02x", $0) }.joined()
        if digest == pin {
            completionHandler(.useCredential, URLCredential(trust: trust))
        } else {
            completionHandler(.cancelAuthenticationChallenge, nil)
        }
    }
}

@MainActor
final class Fetcher: ObservableObject {
    private let defaults = UserDefaults.standard
    private var round = 0

    @Published var plain = "plain: …"
    @Published var post = "post: …"
    @Published var pinned = "pinned: …"

    private var again: Int32 = 0

    init() {
        Task { await fetch() }
        // Another round without a tap: a journey posts this in the device with notifyutil.
        notify_register_dispatch("dev.scratch.simulacrum.fetch.again", &again, DispatchQueue.main) { [weak self] _ in
            Task { await self?.fetch() }
        }
    }

    private var base: URL { URL(string: defaults.string(forKey: "base") ?? "http://127.0.0.1:5830")! }
    private var tls: URL { URL(string: defaults.string(forKey: "tls") ?? "https://127.0.0.1:5831")! }

    func fetch() async {
        round += 1
        plain = "plain: …"
        post = "post: …"
        pinned = "pinned: …"
        async let first = fetchPlain()
        async let second = fetchPost()
        async let third = fetchPinned()
        (plain, post, pinned) = await (first, second, third)
        let now = ["plain": plain, "post": post, "pinned": pinned, "round": "\(round)"]
        if let data = try? JSONSerialization.data(withJSONObject: now, options: [.sortedKeys]),
           let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first {
            try? data.write(to: folder.appendingPathComponent("fetch.json"), options: .atomic)
        }
    }

    private func fetchPlain() async -> String {
        do {
            let (data, response) = try await URLSession.shared.data(from: base.appendingPathComponent("hello.json"))
            let message = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["message"] as? String ?? "?"
            return "plain: \((response as? HTTPURLResponse)?.statusCode ?? 0) \(message)"
        } catch {
            return "plain: failed \((error as NSError).code)"
        }
    }

    private func fetchPost() async -> String {
        var request = URLRequest(url: base.appendingPathComponent("basket"))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: ["item": "apples", "count": 3])
        return await withCheckedContinuation { continuation in
            URLSession.shared.dataTask(with: request) { data, response, error in
                if let error {
                    continuation.resume(returning: "post: failed \((error as NSError).code)")
                    return
                }
                let total = (try? JSONSerialization.jsonObject(with: data ?? Data()) as? [String: Any])?["total"] as? Int ?? -1
                continuation.resume(returning: "post: \((response as? HTTPURLResponse)?.statusCode ?? 0) total \(total)")
            }.resume()
        }
    }

    private func fetchPinned() async -> String {
        let session = URLSession(configuration: .ephemeral, delegate: Pinner(pin: defaults.string(forKey: "pin") ?? ""), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        do {
            let (data, response) = try await session.data(from: tls.appendingPathComponent("pinned.json"))
            let secret = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["secret"] as? String ?? "?"
            return "pinned: \((response as? HTTPURLResponse)?.statusCode ?? 0) \(secret)"
        } catch {
            return "pinned: failed \((error as NSError).code)"
        }
    }
}

struct ContentView: View {
    @ObservedObject var fetcher: Fetcher

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Text("Fetch").font(.largeTitle.bold())
            Text(fetcher.plain).accessibilityIdentifier("plain")
            Text(fetcher.post).accessibilityIdentifier("post")
            Text(fetcher.pinned).accessibilityIdentifier("pinned")
            Button("Fetch again") { Task { await fetcher.fetch() } }
                .buttonStyle(.borderedProminent)
                .accessibilityIdentifier("fetch")
            Spacer()
        }
        .font(.title3.monospacedDigit())
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(24)
    }
}
