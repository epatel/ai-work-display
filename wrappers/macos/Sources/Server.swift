import Foundation

/// Finds or starts the Agent Work Display server. The app carries its own Python and a
/// copy of server.py (Contents/Resources/python and .../server); state and attachments
/// live in Application Support. A server already listening on the port (for example
/// `make run` in the repo) is used as is and left running on quit; one this app started
/// is stopped on quit. When another program holds the port, the next ones are tried.
final class Server {
    /// The port asked for; `port` is the one in use once start() succeeds.
    let preferredPort: Int
    private(set) var port: Int
    private static let portsToTry = 10
    /// Agents run awd.py from here, not from inside the app: that path disappears when the
    /// app is moved, or quits while macOS runs a download from a temporary folder.
    private static let awdCopy = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/AgentWorkDisplay/awd.py")
    let stateURL: URL
    let logURL: URL
    private var process: Process?
    private let resources = Bundle.main.resourceURL!

    var baseURL: URL { URL(string: "http://127.0.0.1:\(port)/")! }

    init(port: Int, stateURL: URL) {
        self.preferredPort = port
        self.port = port
        self.stateURL = stateURL
        let logs = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Logs/AgentWorkDisplay", isDirectory: true)
        try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        logURL = logs.appendingPathComponent("server.log")
    }

    /// Ensures a server answers on the port. Calls back on the main queue with nil on
    /// success or an error message.
    func start(completion: @escaping (String?) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            let error = self.startBlocking()
            DispatchQueue.main.async { completion(error) }
        }
    }

    func stop() {
        guard let p = process, p.isRunning else { return }
        p.terminate()  // SIGTERM: aiohttp shuts down and the state file is already on disk
        let deadline = Date().addingTimeInterval(3)
        while p.isRunning && Date() < deadline { usleep(50_000) }
        if p.isRunning { kill(p.processIdentifier, SIGKILL) }
    }

    // MARK: - Private

    /// Uses the first port that has an Agent Work Display server, or else starts one on
    /// the first free port. Ports held by other programs are skipped.
    private func startBlocking() -> String? {
        let candidates = preferredPort..<(preferredPort + Self.portsToTry)
        if let running = candidates.first(where: isUp) {
            port = running
            return nil
        }
        guard let free = candidates.first(where: Self.isFree) else {
            return "Ports \(candidates.lowerBound)–\(candidates.upperBound - 1) are all used by other programs.\n"
                + "Choose another: defaults write \(Bundle.main.bundleIdentifier ?? "") port <port>"
        }
        port = free
        if let error = launch() { return error }
        return waitUntilUp(timeout: 20)
    }

    /// True when the server can listen on 127.0.0.1:port. SO_REUSEADDR, which the server
    /// sets too: without it a port stays "in use" for a while after a server stops, and a
    /// restarted app would move away from its agents. It also lets bind succeed next to a
    /// program that listens on all interfaces, so a connection must be refused as well.
    private static func isFree(_ port: Int) -> Bool {
        !succeeds(port, connect) && succeeds(port, bind)
    }

    /// Runs `connect` or `bind` on a new socket for 127.0.0.1:port.
    private static func succeeds(
        _ port: Int, _ call: (Int32, UnsafePointer<sockaddr>?, socklen_t) -> Int32
    ) -> Bool {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }
        defer { close(fd) }
        var on: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &on, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(UInt16(port).bigEndian)
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        let result = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                call(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        return result == 0
    }

    /// -E -s: ignore PYTHON* variables and the user's site-packages, so only the bundled
    /// packages load. -B: never write byte code into the (signed, read-only) bundle.
    private func launch() -> String? {
        try? FileManager.default.createDirectory(at: stateURL.deletingLastPathComponent(),
                                                 withIntermediateDirectories: true)
        let p = Process()
        p.executableURL = resources.appendingPathComponent("python/bin/python3")
        p.arguments = ["-E", "-s", "-B", "server.py", "--host", "127.0.0.1", "--port", String(port),
                       "--state", stateURL.path, "--awd-copy", Self.awdCopy.path]
        p.currentDirectoryURL = resources.appendingPathComponent("server", isDirectory: true)
        attachLog(to: p)
        do { try p.run() } catch { return "Could not start the server: \(error.localizedDescription)" }
        process = p
        return nil
    }

    private func waitUntilUp(timeout: TimeInterval) -> String? {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if isUp() { return nil }
            if let p = process, !p.isRunning {
                return "server.py exited (status \(p.terminationStatus)). See \(logURL.path)"
            }
            usleep(200_000)
        }
        return "The server did not answer on port \(port). See \(logURL.path)"
    }

    /// True when an Agent Work Display server answers /api/agents on the port.
    private func isUp() -> Bool { isUp(port) }

    private func isUp(_ port: Int) -> Bool {
        let url = URL(string: "http://127.0.0.1:\(port)/api/agents")!
        var request = URLRequest(url: url)
        request.timeoutInterval = 1
        let done = DispatchSemaphore(value: 0)
        var ok = false
        URLSession.shared.dataTask(with: request) { data, response, _ in
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            ok = status == 200 && data.flatMap { try? JSONSerialization.jsonObject(with: $0) } is [String: Any]
            done.signal()
        }.resume()
        done.wait()
        return ok
    }

    private func attachLog(to p: Process) {
        if !FileManager.default.fileExists(atPath: logURL.path) {
            FileManager.default.createFile(atPath: logURL.path, contents: nil)
        }
        guard let handle = try? FileHandle(forWritingTo: logURL) else { return }
        handle.seekToEndOfFile()
        p.standardOutput = handle
        p.standardError = handle
    }
}
