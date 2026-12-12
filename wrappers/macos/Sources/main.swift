import AppKit
import WebKit

/// Agent Work Display as a Mac app: one window with the page in a WKWebView.
/// Closing the window keeps the app (and the server) running; click the Dock icon to
/// bring it back. Quit stops the server if this app started it.
/// The page's background (--bg in static/index.html). The page is dark only, so the window
/// is painted this color before the page draws, instead of flashing white.
private let pageBackground = NSColor(srgbRed: 0x10 / 255.0, green: 0x12 / 255.0, blue: 0x14 / 255.0, alpha: 1)

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var server: Server!
    private var titleObservation: NSKeyValueObservation?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.mainMenu = MainMenu.build()
        server = Server(port: Self.port(), stateURL: Self.stateURL())
        makeWindow()
        showMessage("Starting the server…")
        server.start { [weak self] error in
            guard let self else { return }
            if let error { self.showMessage(error, isError: true) } else { self.loadPage() }
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { window.makeKeyAndOrderFront(nil) }
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        server?.stop()
    }

    // MARK: - Settings

    /// The state file: `defaults write <bundle id> state <path>` (for example the repo's
    /// data/state.json), else ~/Library/Application Support/AgentWorkDisplay/state.json.
    /// Attachments are kept next to it, in media/.
    private static func stateURL() -> URL {
        if let path = UserDefaults.standard.string(forKey: "state") {
            return URL(fileURLWithPath: (path as NSString).expandingTildeInPath)
        }
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return support.appendingPathComponent("AgentWorkDisplay/state.json")
    }

    /// The port: `defaults write <bundle id> port 9009`, else AWD_PORT, else 8765.
    private static func port() -> Int {
        let stored = UserDefaults.standard.integer(forKey: "port")
        if stored > 0 { return stored }
        return Int(ProcessInfo.processInfo.environment["AWD_PORT"] ?? "") ?? 8765
    }

    // MARK: - Window

    private func makeWindow() {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()  // keeps the page's localStorage (read-aloud settings)
        webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsMagnification = true
        webView.setValue(false, forKey: "drawsBackground")  // show the window color until the page paints
        webView.underPageBackgroundColor = pageBackground
        titleObservation = webView.observe(\.title) { [weak self] view, _ in self?.titleChanged(view.title) }

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 800),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Agent Work Display"
        window.isReleasedWhenClosed = false
        window.backgroundColor = pageBackground
        window.appearance = NSAppearance(named: .darkAqua)
        window.contentView = webView
        window.center()
        window.setFrameAutosaveName("Main")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func loadPage() {
        webView.load(URLRequest(url: server.baseURL))
    }

    private func showMessage(_ text: String, isError: Bool = false) {
        let escaped = text.replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;").replacingOccurrences(of: ">", with: "&gt;")
        let color = isError ? "#e5534b" : "#8b949e"
        let html = """
            <html><body style="background:#101214;font:14px -apple-system;color:\(color);display:flex;align-items:center;
            justify-content:center;height:90vh;white-space:pre-wrap;text-align:center;padding:2em">
            \(escaped)</body></html>
            """
        webView.loadHTMLString(html, baseURL: nil)
    }

    /// The page prefixes its title with "● " when an agent needs attention: show that as
    /// a Dock badge.
    private func titleChanged(_ title: String?) {
        let title = title ?? ""
        let attention = title.hasPrefix("●")
        window.title = attention ? String(title.dropFirst(2)) : (title.isEmpty ? "Agent Work Display" : title)
        NSApp.dockTile.badgeLabel = attention ? "●" : nil
        if attention && !NSApp.isActive { NSApp.requestUserAttention(.informationalRequest) }
    }

    // MARK: - Actions (from the menu)

    @objc func reloadPage(_ sender: Any?) {
        if webView.url?.host == server.baseURL.host { webView.reload() } else { loadPage() }
    }

    @objc func openInBrowser(_ sender: Any?) {
        NSWorkspace.shared.open(webView.url?.scheme == "http" ? webView.url! : server.baseURL)
    }

    @objc func showServerLog(_ sender: Any?) {
        NSWorkspace.shared.open(server.logURL)
    }

    @objc func zoomIn(_ sender: Any?) { webView.pageZoom = min(webView.pageZoom + 0.1, 3) }
    @objc func zoomOut(_ sender: Any?) { webView.pageZoom = max(webView.pageZoom - 0.1, 0.5) }
    @objc func actualSize(_ sender: Any?) { webView.pageZoom = 1 }

    // MARK: - WKNavigationDelegate / WKUIDelegate

    /// The page itself stays in the app; any other link opens in the default browser.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        if staysInApp(url) {
            decisionHandler(.allow)
        } else {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
        }
    }

    /// target="_blank" links (attachments, external links) open in the default browser.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url { NSWorkspace.shared.open(url) }
        return nil
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.runModal()
        completionHandler()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.beginSheetModal(for: window) { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        loadPage()
    }

    private func staysInApp(_ url: URL) -> Bool {
        isOwnPage(url) || ["about", "data"].contains(url.scheme ?? "")
    }

    private func isOwnPage(_ url: URL) -> Bool {
        url.host == server.baseURL.host && url.port == server.baseURL.port && !url.path.hasPrefix("/media/")
    }
}

enum MainMenu {
    static func build() -> NSMenu {
        let main = NSMenu()
        main.addItem(submenu(appMenu()))
        main.addItem(submenu(editMenu()))
        main.addItem(submenu(viewMenu()))
        let window = windowMenu()
        main.addItem(submenu(window))
        NSApp.windowsMenu = window
        return main
    }

    private static func submenu(_ menu: NSMenu) -> NSMenuItem {
        let item = NSMenuItem()
        item.submenu = menu
        return item
    }

    private static func item(_ title: String, _ action: Selector, _ key: String,
                             _ mods: NSEvent.ModifierFlags = .command) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
        item.keyEquivalentModifierMask = mods
        return item
    }

    private static func appMenu() -> NSMenu {
        let name = "Agent Work Display"
        let menu = NSMenu(title: name)
        menu.addItem(item("About \(name)", #selector(NSApplication.orderFrontStandardAboutPanel(_:)), ""))
        menu.addItem(.separator())
        menu.addItem(item("Hide \(name)", #selector(NSApplication.hide(_:)), "h"))
        menu.addItem(item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]))
        menu.addItem(item("Show All", #selector(NSApplication.unhideAllApplications(_:)), ""))
        menu.addItem(.separator())
        menu.addItem(item("Quit \(name)", #selector(NSApplication.terminate(_:)), "q"))
        return menu
    }

    /// Without these, copy and paste do not work in the page's text fields.
    private static func editMenu() -> NSMenu {
        let menu = NSMenu(title: "Edit")
        menu.addItem(item("Undo", Selector(("undo:")), "z"))
        menu.addItem(item("Redo", Selector(("redo:")), "z", [.command, .shift]))
        menu.addItem(.separator())
        menu.addItem(item("Cut", #selector(NSText.cut(_:)), "x"))
        menu.addItem(item("Copy", #selector(NSText.copy(_:)), "c"))
        menu.addItem(item("Paste", #selector(NSText.paste(_:)), "v"))
        menu.addItem(item("Select All", #selector(NSText.selectAll(_:)), "a"))
        return menu
    }

    private static func viewMenu() -> NSMenu {
        let menu = NSMenu(title: "View")
        menu.addItem(item("Reload", #selector(AppDelegate.reloadPage(_:)), "r"))
        menu.addItem(item("Open in Browser", #selector(AppDelegate.openInBrowser(_:)), "o", [.command, .shift]))
        menu.addItem(item("Show Server Log", #selector(AppDelegate.showServerLog(_:)), "l", [.command, .shift]))
        menu.addItem(.separator())
        menu.addItem(item("Actual Size", #selector(AppDelegate.actualSize(_:)), "0"))
        menu.addItem(item("Zoom In", #selector(AppDelegate.zoomIn(_:)), "+"))
        menu.addItem(item("Zoom Out", #selector(AppDelegate.zoomOut(_:)), "-"))
        return menu
    }

    private static func windowMenu() -> NSMenu {
        let menu = NSMenu(title: "Window")
        menu.addItem(item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"))
        menu.addItem(item("Close", #selector(NSWindow.performClose(_:)), "w"))
        return menu
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)

// `kill` (SIGTERM) quits like Cmd-Q, so the server this app started is stopped too.
signal(SIGTERM, SIG_IGN)
let sigterm = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
sigterm.setEventHandler { NSApp.terminate(nil) }
sigterm.resume()

app.run()
