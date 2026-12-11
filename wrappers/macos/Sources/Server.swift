import Foundation

/// Finds or starts the Agent Work Display server. The app carries its own Python and a
/// copy of server.py (Contents/Resources/python and .../server); state and attachments
/// live in Application Support. A server already listening on the port (for example
/// `make run` in the repo) is used as is and left running on quit; one this app started
/// is stopped on quit.
final class Server {
    let port: Int
    let stateURL: URL
    let logURL: URL
    private var process: Process?
    private let resources = Bundle.main.resourceURL!

    var baseURL: URL { URL(string: "http://127.0.0.1:\(port)/")! }

    init(port: Int, stateURL: URL) {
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

    private func startBlocking() -> String? {
        if isUp() { return nil }
        if let error = launch() { return error }
        return waitUntilUp(timeout: 20)
    }

    /// -E -s: ignore PYTHON* variables and the user's site-packages, so only the bundled
    /// packages load. -B: never write byte code into the (signed, read-only) bundle.
    private func launch() -> String? {
        try? FileManager.default.createDirectory(at: stateURL.deletingLastPathComponent(),
                                                 withIntermediateDirectories: true)
        let p = Process()
        p.executableURL = resources.appendingPathComponent("python/bin/python3")
        p.arguments = ["-E", "-s", "-B", "server.py", "--host", "127.0.0.1", "--port", String(port),
                       "--state", stateURL.path]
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
    private func isUp() -> Bool {
        var request = URLRequest(url: baseURL.appendingPathComponent("api/agents"))
        request.timeoutInterval = 1
        let done = DispatchSemaphore(value: 0)
        var ok = false
        URLSession.shared.dataTask(with: request) { data, response, _ in
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            ok = status == 200 && data.flatMap { try? JSONSerialization.jsonObject(with: $0) } != nil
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
