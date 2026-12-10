import notify
import SwiftUI
import WebKit

// The network an app has besides URLSession's data tasks, each part started by a button or by a Darwin notification
// that a journey posts in the device with notifyutil:
//   page        a WKWebView loads BASE/web/page.html, which has a style sheet, a picture and a script, and the script
//               fetches data.json; the page tells the app what became of each (dev.scratch.simulacrum.web.page)
//   socket      a URLSessionWebSocketTask to WS sends a line and reads the echo (….web.socket)
//   talk        a URLSessionWebSocketTask to WS/talk, a server that talks by itself: each message and how long after
//               the task was resumed it came, one line sent once the first has come, and how the server closed it
//               (….web.talk)
//   background  a download in a background URLSession, which nsurlsessiond carries out (….web.background)
//   public      plain GETs from public servers: https://www.apple.com/ as it comes, and https://cloudflare-quic.com/
//               with assumesHTTP3Capable, each with the protocol that URLSession's metrics name (….web.public)
// Where the servers are comes as launch arguments (-base, -ws) from web_device.py. What each part came to goes into a
// label and into Documents/web.json, under the part's name with its round.
// A web socket's messages, each with how long after the task was resumed it came, until the server closes it; one line
// sent as soon as the first message has come.
final class Talker: @unchecked Sendable {
    let task: URLSessionWebSocketTask
    let began = Date()
    let done: @Sendable ([String: Any]) -> Void
    private var got: [[String: Any]] = []
    private var sentAt: Double?
    private let lock = NSLock()

    init(task: URLSessionWebSocketTask, done: @escaping @Sendable ([String: Any]) -> Void) {
        self.task = task
        self.done = done
    }

    private func since() -> Double { (Date().timeIntervalSince(began) * 1000).rounded() / 1000 }

    func listen() {
        task.receive { result in
            switch result {
            case .success(let message):
                let text: String
                switch message {
                case .string(let string): text = string
                case .data(let data): text = data.base64EncodedString()
                @unknown default: text = ""
                }
                self.lock.lock()
                self.got.append(["data": text, "at": self.since()])
                let first = self.sentAt == nil
                if first { self.sentAt = self.since() }
                self.lock.unlock()
                if first { self.task.send(.string("hello, talker")) { _ in } }
                self.listen()
            case .failure(let error):
                self.lock.lock()
                let said: [String: Any] = ["got": self.got, "sentAt": self.sentAt ?? -1, "closeCode": self.task.closeCode.rawValue,
                                           "closeReason": self.task.closeReason.flatMap { String(data: $0, encoding: .utf8) } ?? "",
                                           "error": (error as NSError).code, "upgrade": (self.task.response as? HTTPURLResponse)?.statusCode ?? 0]
                self.lock.unlock()
                self.done(said)
            }
        }
    }
}

@main
struct WebApp: App {
    @StateObject private var lab = Lab()

    var body: some Scene {
        WindowGroup {
            ContentView(lab: lab)
        }
    }
}

let Parts = ["page", "socket", "talk", "background", "public"]

@MainActor
final class Lab: NSObject, ObservableObject, WKNavigationDelegate, WKScriptMessageHandler {
    let webView: WKWebView
    @Published var lines: [String: String] = [:]
    private var results: [String: Any] = [:]
    private var rounds: [String: Int] = [:]
    private var tokens: [Int32] = Array(repeating: 0, count: Parts.count)
    private var pageEnded = 0
    private var pageSaid: [String: Any] = [:]
    private lazy var downloads = Downloads(lab: self)
    private let defaults = UserDefaults.standard

    private var base: String { defaults.string(forKey: "base") ?? "http://127.0.0.1:5850" }
    private var ws: String { defaults.string(forKey: "ws") ?? "ws://127.0.0.1:5852" }

    override init() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()      // no disk cache between rounds
        webView = WKWebView(frame: .zero, configuration: configuration)
        super.init()
        configuration.userContentController.add(self, name: "done")
        webView.navigationDelegate = self
        for (index, part) in Parts.enumerated() {
            notify_register_dispatch("dev.scratch.simulacrum.web.\(part)", &tokens[index], DispatchQueue.main) { [weak self] _ in
                Task { @MainActor in self?.start(part) }
            }
        }
        // The background session is made again at once, so that a download of an earlier launch reports to this one.
        _ = downloads.session
        report("ready", ["pid": Int(getpid())])
    }

    func start(_ part: String) {
        switch part {
        case "page": page()
        case "socket": socket()
        case "talk": talk()
        case "background": background()
        case "public": publicOnes()
        default: break
        }
    }

    private func nextRound(_ part: String) -> Int {
        rounds[part, default: 0] += 1
        lines[part] = "\(part): …"
        return rounds[part]!
    }

    func report(_ part: String, _ said: [String: Any], round: Int? = nil) {
        var said = said
        said["round"] = round ?? rounds[part] ?? 0
        said["at"] = Date().timeIntervalSince1970
        results[part] = said
        lines[part] = "\(part): " + said.filter { !["round", "at"].contains($0.key) }.sorted { $0.key < $1.key }
            .map { "\($0.key) \($0.value)" }.joined(separator: "; ")
        if let data = try? JSONSerialization.data(withJSONObject: results, options: [.sortedKeys]),
           let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first {
            try? data.write(to: folder.appendingPathComponent("web.json"), options: .atomic)
        }
    }

    // The page.

    private func page() {
        let round = nextRound("page")
        pageSaid = [:]
        let url = URL(string: "\(base)/web/page.html?round=\(round)")!
        webView.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData, timeoutInterval: 20))
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { [weak self] in
            self?.endPage(round, ["ended": "no word from the page in 30 s"])
        }
    }

    private func endPage(_ round: Int, _ said: [String: Any]) {
        guard pageEnded < round, rounds["page"] == round else { return }
        pageEnded = round
        report("page", pageSaid.merging(said) { _, new in new }, round: round)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let said = message.body as? [String: Any] else { return }
        endPage((said["round"] as? Int) ?? rounds["page"] ?? 0, said)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        pageSaid["status"] = (navigationResponse.response as? HTTPURLResponse)?.statusCode ?? 0
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        endPage(rounds["page"] ?? 0, told(error, ["document": "failed \((error as NSError).code)"]))
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        endPage(rounds["page"] ?? 0, told(error, ["document": "failed later \((error as NSError).code)"]))
    }

    // What the navigation delegate was told of a failure, as an app reads it: the domain, its words, the failing URL,
    // whether Swift sees a URLError, the keys, and the underlying error.
    private func told(_ error: Error, _ said: [String: Any]) -> [String: Any] {
        let error = error as NSError
        var said = said
        said["domain"] = error.domain
        said["words"] = error.localizedDescription
        said["failingURL"] = (error.userInfo[NSURLErrorFailingURLStringErrorKey] as? String) ?? ""
        said["failingURLObject"] = (error.userInfo[NSURLErrorFailingURLErrorKey] as? URL)?.absoluteString ?? ""
        said["urlError"] = (error as Error as? URLError).map { "\($0.code.rawValue)" } ?? "no"
        said["keys"] = error.userInfo.keys.sorted().joined(separator: " ")
        said["values"] = error.userInfo.filter { $0.value is String || $0.value is NSNumber }.mapValues { "\($0)" }
        if let code = error.userInfo["_kCFStreamErrorCodeKey"] {
            said["stream"] = "\(error.userInfo["_kCFStreamErrorDomainKey"] ?? "") \(code)"
        }
        if let under = error.userInfo[NSUnderlyingErrorKey] as? NSError {
            said["underlying"] = "\(under.domain) \(under.code): " + under.userInfo.keys.sorted().joined(separator: " ")
            said["underlyingURL"] = (under.userInfo[NSURLErrorFailingURLStringErrorKey] as? String) ?? ""
        }
        return said
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        endPage(rounds["page"] ?? 0, ["ended": "the web content process ended"])
    }

    // The web socket.

    private func socket() {
        let round = nextRound("socket")
        let task = URLSession.shared.webSocketTask(with: URLRequest(url: URL(string: "\(ws)/echo")!, timeoutInterval: 15))
        task.resume()
        let finish: @Sendable (String) -> Void = { text in
            let status = (task.response as? HTTPURLResponse)?.statusCode ?? 0
            task.cancel(with: .normalClosure, reason: nil)
            Task { @MainActor [weak self] in self?.report("socket", ["socket": text, "upgrade": status], round: round) }
        }
        task.send(.string("hello \(round)")) { error in
            if let error {
                finish("send failed \((error as NSError).code)")
                return
            }
            task.receive { result in
                switch result {
                case .success(.string(let text)): finish("echo \(text)")
                case .success(.data(let data)): finish("echo \(data.count) bytes")
                case .success: finish("echo of another kind")
                case .failure(let error): finish("receive failed \((error as NSError).code)")
                }
            }
        }
    }

    // The web socket whose server talks by itself.

    private func talk() {
        let round = nextRound("talk")
        let task = URLSession.shared.webSocketTask(with: URL(string: "\(ws)/talk")!)
        let talker = Talker(task: task) { [weak self] said in
            Task { @MainActor in self?.report("talk", said, round: round) }
        }
        task.resume()
        talker.listen()
    }

    // The background download.

    private func background() {
        let round = nextRound("background")
        let task = downloads.session.downloadTask(with: URL(string: "\(base)/web/download.bin?round=\(round)")!)
        task.taskDescription = "\(round)"
        task.resume()
    }

    // Public servers over HTTP/2 and HTTP/3.

    private func publicOnes() {
        let round = nextRound("public")
        Task {
            let session = URLSession(configuration: .ephemeral)
            async let two = Lab.get(session, "https://www.apple.com/", http3: false)
            async let three = Lab.get(session, "https://cloudflare-quic.com/", http3: true)
            let (first, second) = await (two, three)
            session.finishTasksAndInvalidate()
            report("public", ["http2": first, "http3": second], round: round)
        }
    }

    nonisolated static func get(_ session: URLSession, _ address: String, http3: Bool) async -> String {
        var request = URLRequest(url: URL(string: address)!, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20)
        request.assumesHTTP3Capable = http3
        let metrics = Metrics()
        do {
            let (data, response) = try await session.data(for: request, delegate: metrics)
            return "\((response as? HTTPURLResponse)?.statusCode ?? 0) \(metrics.name) \(data.count) bytes"
        } catch {
            return "failed \((error as NSError).code)"
        }
    }
}

final class Metrics: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    private let lock = NSLock()
    private var protocolName = "?"
    var name: String { lock.withLock { protocolName } }

    func urlSession(_ session: URLSession, task: URLSessionTask, didFinishCollecting metrics: URLSessionTaskMetrics) {
        let named = metrics.transactionMetrics.last?.networkProtocolName ?? "none"
        lock.withLock { protocolName = named }
    }
}

final class Downloads: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
    weak var lab: Lab?
    lazy var session: URLSession = {
        let configuration = URLSessionConfiguration.background(withIdentifier: "dev.scratch.simulacrum.web.background")
        configuration.isDiscretionary = false
        configuration.sessionSendsLaunchEvents = true
        return URLSession(configuration: configuration, delegate: self, delegateQueue: .main)
    }()

    init(lab: Lab) {
        self.lab = lab
    }

    private func tell(_ task: URLSessionTask, _ said: [String: Any]) {
        let round = Int(task.taskDescription ?? "") ?? 0
        let status = (task.response as? HTTPURLResponse)?.statusCode ?? 0
        let lab = self.lab
        MainActor.assumeIsolated {
            lab?.report("background", said.merging(["status": status]) { old, _ in old }, round: round)
        }
    }

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        let data = (try? Data(contentsOf: location)) ?? Data()
        let text = String(data: data.prefix(80), encoding: .utf8) ?? "\(data.count) bytes"
        tell(downloadTask, ["background": "\(data.count) bytes", "begins": text])
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        if let error {
            tell(task, ["background": "failed \((error as NSError).code)"])
        }
    }
}

struct WebView: UIViewRepresentable {
    let webView: WKWebView

    func makeUIView(context: Context) -> WKWebView { webView }
    func updateUIView(_ uiView: WKWebView, context: Context) {}
}

struct ContentView: View {
    @ObservedObject var lab: Lab

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Web").font(.largeTitle.bold())
            ForEach(Parts, id: \.self) { part in
                Button(lab.lines[part] ?? "\(part): not yet") { lab.start(part) }
                    .accessibilityIdentifier(part)
                    .lineLimit(3)
            }
            WebView(webView: lab.webView)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .border(.secondary)
        }
        .font(.footnote.monospacedDigit())
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
    }
}
