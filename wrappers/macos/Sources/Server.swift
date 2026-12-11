import Foundation

/// Finds or starts the Agent Work Display server (server.py from the repo).
/// A server already listening on the port is used as is and left running on quit;
/// one this app started is stopped on quit.
final class Server {
    let repo: URL
    let port: Int
    let logURL: URL
    private var process: Process?

    var baseURL: URL { URL(string: "http://127.0.0.1:\(port)/")! }

    init(repo: URL, port: Int) {
        self.repo = repo
        self.port = port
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
        guard FileManager.default.fileExists(atPath: repo.appendingPathComponent("server.py").path) else {
            return "server.py not found in \(repo.path). Rebuild the app from the repo, or set the path:\n"
                + "defaults write \(Bundle.main.bundleIdentifier ?? "") repo /path/to/ai-work-display"
        }
        if let error = runSetup() { return error }
        if let error = launch() { return error }
        return waitUntilUp(timeout: 20)
    }

    /// `make setup` creates the venv and downloads mermaid; it is quick when done already.
    /// A login shell gives it the user's PATH (python3.1x, curl) when launched from Finder.
    private func runSetup() -> String? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/zsh")
        p.arguments = ["-lc", "make setup"]
        p.currentDirectoryURL = repo
        attachLog(to: p)
        do { try p.run() } catch { return "Could not run make setup: \(error.localizedDescription)" }
        p.waitUntilExit()
        return p.terminationStatus == 0 ? nil : "make setup failed in \(repo.path). See \(logURL.path)"
    }

    private func launch() -> String? {
        let p = Process()
        p.executableURL = repo.appendingPathComponent(".venv/bin/python")
        p.arguments = ["server.py", "--host", "127.0.0.1", "--port", String(port)]
        p.currentDirectoryURL = repo
        attachLog(to: p)
        do { try p.run() } catch { return "Could not start server.py: \(error.localizedDescription)" }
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
