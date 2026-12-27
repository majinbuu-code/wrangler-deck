// Wrangler Deck 的外壳：启动自带的 Python 程序，在菜单栏显示额度，用窗口打开页面，快用完时提醒。
// 所有读写都由 Python 完成，这里不碰账号和配置。
import AppKit
import ServiceManagement
import SwiftUI
import UserNotifications
import WebKit

let port = ProcessInfo.processInfo.environment["TOOLBOX_PORT"] ?? "4517"
let base = "http://127.0.0.1:\(port)"

struct Limit: Decodable, Hashable { let group, label, resets: String; let used: Double; var elapsed: Double? = nil; var hint: String? = nil }
// 窗口 2 和主窗口是同一个应用，靠 id 区分；bar 为 false 时不在菜单栏占位置
struct AppQuota: Decodable, Identifiable { let id, app, name, email, note: String; let limits: [Limit]; let used: Double?; let bar: Bool }
struct Quota: Decodable { let apps: [AppQuota] }
struct Alert: Decodable { let id, app, title, body: String }
struct Alerts: Decodable { let alerts: [Alert] }
struct Hello: Decodable { let app: String }

func percent(_ v: Double) -> String { v > 0 && v < 1 ? "<1%" : "\(Int(v.rounded()))%" }

func call<T: Decodable>(_ path: String, post: Bool = false, timeout: Double = 100) async throws -> T {
    var r = URLRequest(url: URL(string: base + "/api/" + path)!, timeoutInterval: timeout)
    if post {
        r.httpMethod = "POST"; r.httpBody = Data("{}".utf8)
        r.setValue(base, forHTTPHeaderField: "Origin"); r.setValue("1", forHTTPHeaderField: "X-Toolbox")
    }
    let (data, reply) = try await session.data(for: r)
    guard (reply as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
    return try JSONDecoder().decode(T.self, from: data)
}
// 只连本机，不走系统代理
let session: URLSession = { let c = URLSessionConfiguration.ephemeral; c.connectionProxyDictionary = [:]; return URLSession(configuration: c) }()

/// 自带的 Python 程序。已经有一个工具箱在运行时直接用它，不重复启动。
@MainActor final class Server {
    private var process: Process?, pipe: Pipe?

    func ready() async -> String? {
        if await alive() { return nil }
        if process?.isRunning != true {
            guard let python = Self.python() else { return "需要 Python 3.11 或更新的版本，请先从 python.org 安装。" }
            do { try start(python) } catch { return "没能启动 Wrangler Deck。" }
        }
        for _ in 0..<50 {
            try? await Task.sleep(for: .milliseconds(200))
            if await alive() { return nil }
            if process?.isRunning != true { break }
        }
        return "Wrangler Deck 没有启动成功，\(port) 端口可能被其他程序占用。"
    }

    private func alive() async -> Bool { (try? await call("hello", timeout: 3) as Hello)?.app == "ai-toolbox" }

    private func start(_ python: String) throws {
        let p = Process(), input = Pipe(), home = NSHomeDirectory()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = ["-B", Bundle.main.resourceURL!.appendingPathComponent("toolbox/server.py").path]
        p.currentDirectoryURL = URL(fileURLWithPath: home)
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "\(home)/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["LANG"] = "zh_CN.UTF-8"; env["PYTHONUTF8"] = "1"; env["PORT"] = port; env["TOOLBOX_CHILD"] = "1"
        env["TOOLBOX_CACHE"] = home + "/Library/Caches/AI 工具箱"
        p.environment = env; p.standardInput = input
        p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
        try p.run()
        process = p; pipe = input  // 软件退出时管道关闭，Python 做完手上的事就跟着退出
    }

    static func python() -> String? {
        let root = "/Library/Frameworks/Python.framework/Versions"
        let versions = ((try? FileManager.default.contentsOfDirectory(atPath: root)) ?? []).filter { $0.hasPrefix("3.") }
            .sorted { $0.compare($1, options: .numeric) == .orderedAscending }
        for path in versions.map({ "\(root)/\($0)/bin/python3" }) + ["/opt/homebrew/bin/python3", "/usr/local/bin/python3"] where FileManager.default.isExecutableFile(atPath: path) {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: path); p.arguments = ["-c", "import sys; sys.exit(sys.version_info < (3, 11))"]
            p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
            if (try? p.run()) != nil { p.waitUntilExit(); if p.terminationStatus == 0 { return path } }
        }
        return nil
    }
}

@MainActor final class Model: ObservableObject {
    @Published var apps: [AppQuota] = []
    @Published var error: String?
    @Published var loading = false
    @Published var remind = UserDefaults.standard.object(forKey: "remind") as? Bool ?? false
    @Published var atLogin = SMAppService.mainApp.status == .enabled
    @Published var message: String?
    let server = Server()
    var changed: () -> Void = {}

    func refresh(fresh: Bool = false) async {
        if loading { return }
        loading = true
        defer { loading = false; changed() }
        if let problem = await server.ready() { error = problem; return }
        do {
            let q: Quota = try await call(fresh ? "watch?fresh=1" : "watch")
            apps = q.apps; error = nil
        } catch { self.error = "没有读到额度，稍后会再试。"; return }
        if remind { await notify() }
    }

    private func notify() async {
        let center = UNUserNotificationCenter.current()
        guard await center.notificationSettings().authorizationStatus == .authorized,
              let new: Alerts = try? await call("watch/alerts", post: true) else { return }
        for a in new.alerts {
            let c = UNMutableNotificationContent()
            c.title = a.title; c.body = a.body; c.sound = .default; c.userInfo = ["app": a.app]
            try? await center.add(UNNotificationRequest(identifier: a.id, content: c, trigger: nil))
        }
    }

    func setRemind(_ on: Bool) async {
        message = nil
        if on, (try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])) != true {
            message = "请在“系统设置 → 通知”里允许 Wrangler Deck 发通知。"
            remind = false; return
        }
        remind = on; UserDefaults.standard.set(on, forKey: "remind")
        if on { await notify() }
    }

    func setAtLogin(_ on: Bool) {
        message = nil
        do { try on ? SMAppService.mainApp.register() : SMAppService.mainApp.unregister() } catch { message = "没有设置成功，请在“系统设置 → 登录项”里修改。" }
        atLogin = SMAppService.mainApp.status == .enabled
    }
}

// 配色和网页版一致，浅色和深色各一套
func tint(_ light: UInt32, _ dark: UInt32) -> Color {
    Color(nsColor: NSColor(name: nil) { look in
        let v = look.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? dark : light
        return NSColor(srgbRed: CGFloat(v >> 16) / 255, green: CGFloat(v >> 8 & 255) / 255, blue: CGFloat(v & 255) / 255, alpha: 1)
    })
}
let clay = tint(0xA9583E, 0xCF7557), paper = tint(0xFAF9F5, 0x181715), shade = tint(0xEFE9DE, 0x252320), track = tint(0xD9D0BF, 0x45413B)
let ink = tint(0x141413, 0xFAF9F5), muted = tint(0x625F58, 0xA8A59D), warn = tint(0x8A6100, 0xE0B04A), bad = tint(0xB23A3A, 0xEC8B8B)

struct Panel: View {
    @ObservedObject var model: Model
    let open: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text("Wrangler Deck").font(.system(size: 17, design: .serif))
                Spacer()
                if model.loading { ProgressView().controlSize(.small) }
                Button { Task { await model.refresh(fresh: true) } } label: { Image(systemName: "arrow.clockwise") }
                    .buttonStyle(.borderless).disabled(model.loading).help("刷新额度").accessibilityLabel("刷新额度")
            }
            if let e = model.error { Text(e).font(.callout).foregroundStyle(bad).fixedSize(horizontal: false, vertical: true) }
            if model.apps.isEmpty && model.error == nil { Text("正在读取额度…").font(.callout).foregroundStyle(muted) }
            ForEach(model.apps) { card($0) }
            Divider()
            Toggle("额度快用完、用完和恢复时提醒我", isOn: Binding(get: { model.remind }, set: { v in Task { await model.setRemind(v) } }))
            Toggle("开机时自动打开", isOn: Binding(get: { model.atLogin }, set: { model.setAtLogin($0) }))
            if let m = model.message { Text(m).font(.caption).foregroundStyle(bad).fixedSize(horizontal: false, vertical: true) }
            HStack {
                Button("打开 Wrangler Deck") { open("overview") }.buttonStyle(.borderedProminent).tint(clay)
                Spacer()
                Button("退出") { NSApp.terminate(nil) }
            }
        }
        .font(.system(size: 13)).toggleStyle(.checkbox).foregroundStyle(ink).padding(18).frame(width: 330).background(paper)
    }

    func card(_ a: AppQuota) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Button { open(a.app == "codex" ? "accounts" : "antigravity/accounts") } label: {
                HStack(spacing: 8) {
                    if let i = icon(a.app, 20) { Image(nsImage: i) }
                    Text(a.name).font(.system(size: 14, weight: .semibold))
                    Text(a.email).font(.caption).foregroundStyle(muted).lineLimit(1)
                    Spacer()
                    Image(systemName: "chevron.right").font(.caption2).foregroundStyle(muted)
                }.contentShape(Rectangle())
            }.buttonStyle(.plain).help("打开 \(a.name) 的账号页")
            ForEach(Array(a.limits.enumerated()), id: \.offset) { i, l in
                VStack(alignment: .leading, spacing: 5) {
                    if !l.group.isEmpty && (i == 0 || a.limits[i - 1].group != l.group) { Text(l.group).fontWeight(.semibold).padding(.top, i == 0 ? 0 : 4) }
                    HStack(alignment: .firstTextBaseline) {
                        Text(l.label)
                        if !l.resets.isEmpty { Text("\(l.resets) 重置").font(.system(size: 11)).foregroundStyle(muted) }
                        Spacer()
                        Text("已用 " + percent(l.used)).monospacedDigit().foregroundStyle(tone(l.used))
                    }
                    ZStack(alignment: .leading) {
                        Capsule().fill(track)
                        GeometryReader { g in
                            Capsule().fill(l.used >= 100 ? bad : clay).frame(width: g.size.width * min(1, l.used / 100))
                            // 竖线是时间走到的位置
                            if let e = l.elapsed { Capsule().fill(ink).frame(width: 2, height: 11).offset(x: g.size.width * min(1, e / 100) - 1, y: -3) }
                        }
                    }.frame(height: 5)
                    if let h = l.hint, !h.isEmpty { Text(h).font(.system(size: 11)).foregroundStyle(h.hasSuffix("用完") ? warn : muted) }
                }.font(.system(size: 12)).accessibilityElement(children: .combine)
            }
            Text(a.note).font(.caption2).foregroundStyle(muted).fixedSize(horizontal: false, vertical: true)
        }
        .padding(12).background(RoundedRectangle(cornerRadius: 10).fill(shade))
    }
    func tone(_ v: Double) -> Color { v >= 100 ? bad : v >= 80 ? warn : ink }
}

func icon(_ app: String, _ size: CGFloat) -> NSImage? {
    guard let url = Bundle.main.resourceURL?.appendingPathComponent("toolbox/web/img/app-\(app).png"), let i = NSImage(contentsOf: url) else { return nil }
    i.size = NSSize(width: size, height: size)
    return i
}

@MainActor final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKUIDelegate, WKNavigationDelegate, WKDownloadDelegate, UNUserNotificationCenterDelegate {
    let model = Model(), popover = NSPopover()
    var item: NSStatusItem!, window: NSWindow?, web: WKWebView?, timer: Timer?

    func applicationDidFinishLaunching(_ n: Notification) {
        UNUserNotificationCenter.current().delegate = self
        buildMenu()
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.target = self; item.button?.action = #selector(toggle)
        popover.behavior = .transient
        let host = NSHostingController(rootView: Panel(model: model) { [weak self] in self?.show($0) })
        host.sizingOptions = .preferredContentSize
        popover.contentViewController = host
        model.changed = { [weak self] in self?.draw() }
        draw()
        // Codex 每分钟读一次本机记录；Antigravity 由后台控制，10 分钟才查一次
        timer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in Task { @MainActor in await self?.model.refresh() } }
        timer?.tolerance = 10
        // 开机自动打开时只留在菜单栏，不弹窗口
        let atLogin = NSAppleEventManager.shared().currentAppleEvent?.paramDescriptor(forKeyword: keyAEPropData)?.enumCodeValue == keyAELaunchedAsLogInItem
        // 测试用：把面板画成图片存到这个文件夹，然后退出
        let shots = ProcessInfo.processInfo.environment["TOOLBOX_SHOTS"], panelOnly = shots != nil
        Task { await model.refresh(); if let shots { await snapshot(shots) } }
        if !atLogin && !panelOnly { show("overview") }
    }

    func draw() {
        let text = NSMutableAttributedString(), font = NSFont.monospacedDigitSystemFont(ofSize: 12, weight: .medium)
        for a in model.apps where a.bar {
            if text.length > 0 { text.append(NSAttributedString(string: "  ")) }
            let pic = NSTextAttachment(); pic.image = icon(a.app, 15); pic.bounds = NSRect(x: 0, y: -3, width: 15, height: 15)
            text.append(NSAttributedString(attachment: pic))
            var style: [NSAttributedString.Key: Any] = [.font: font]
            if let u = a.used, u >= 80 { style[.foregroundColor] = u >= 100 ? NSColor.systemRed : NSColor.systemOrange }
            text.append(NSAttributedString(string: (a.id == "codex2" ? " ② " : " ") + (a.used.map(percent) ?? "–"), attributes: style))
        }
        if model.apps.isEmpty { text.append(NSAttributedString(string: model.error == nil ? "AI …" : "AI !", attributes: [.font: font])) }
        item.button?.attributedTitle = text
        let spoken = model.apps.map { "\($0.name) 已用 \($0.used.map(percent) ?? "未知")" }.joined(separator: "，")
        item.button?.toolTip = spoken.isEmpty ? "Wrangler Deck" : spoken
        item.button?.setAccessibilityLabel(spoken.isEmpty ? "Wrangler Deck" : spoken)
    }

    func snapshot(_ folder: String) async {
        popover.behavior = .applicationDefined
        let real = model.apps
        let high = real.map { a in AppQuota(id: a.id, app: a.app, name: a.name, email: a.email, note: a.note, limits: a.limits.enumerated().map { i, l in Limit(group: l.group, label: l.label, resets: l.resets, used: i % 2 == 0 ? 86 : 100, elapsed: l.elapsed, hint: i % 2 == 0 && a.app == "codex" ? "照现在的速度，约 01:46 用完" : nil) }, used: a.app == "codex" ? 86 : 100, bar: true) }
        for (name, look, apps) in [("light", NSAppearance.Name.aqua, real), ("dark", .darkAqua, real), ("high", .aqua, high)] {
            popover.close(); popover.appearance = NSAppearance(named: look); model.apps = apps; draw()
            if !popover.isShown, let b = item.button { popover.show(relativeTo: b.bounds, of: b, preferredEdge: .minY) }
            try? await Task.sleep(for: .seconds(1))
            for (part, view) in [("panel", popover.contentViewController?.view), ("bar", item.button as NSView?)] {
                guard let view, let r = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { continue }
                view.cacheDisplay(in: view.bounds, to: r)
                try? r.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: "\(folder)/\(name)-\(part).png"))
            }
        }
        NSApp.terminate(nil)
    }

    @objc func toggle() {
        guard let b = item.button else { return }
        if popover.isShown { popover.performClose(nil); return }
        popover.appearance = NSApp.effectiveAppearance  // 菜单栏的深浅可能和系统不同，以系统为准
        model.message = nil; model.atLogin = SMAppService.mainApp.status == .enabled
        popover.show(relativeTo: b.bounds, of: b, preferredEdge: .minY)
        popover.contentViewController?.view.window?.makeKey()
        Task { await model.refresh() }
    }

    func show(_ page: String) {
        popover.performClose(nil)
        if window == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 910), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
            w.title = "Wrangler Deck"; w.isReleasedWhenClosed = false; w.minSize = NSSize(width: 960, height: 640); w.delegate = self
            w.center(); w.setFrameAutosaveName("main")
            let config = WKWebViewConfiguration(); config.websiteDataStore = .nonPersistent()
            let v = WKWebView(frame: .zero, configuration: config)
            v.uiDelegate = self; v.navigationDelegate = self; w.contentView = v
            window = w; web = v
        }
        NSApp.setActivationPolicy(.regular)
        window?.makeKeyAndOrderFront(nil); NSApp.activate()
        Task {
            if let problem = await model.server.ready() {
                let safe = problem.replacingOccurrences(of: "<", with: "&lt;")
                web?.loadHTMLString("<body style='font:16px system-ui;display:grid;place-items:center;height:90vh'><p>\(safe)</p>", baseURL: nil); return
            }
            if web?.url?.absoluteString.hasPrefix(base) == true {
                _ = try? await web?.callAsyncJavaScript("location.hash = page", arguments: ["page": page], contentWorld: .page)
            } else { web?.load(URLRequest(url: URL(string: base + "/#" + page)!)) }
        }
    }

    // 关掉窗口后留在菜单栏，不占 Dock；页面留着，没保存的草稿不会丢
    func windowWillClose(_ n: Notification) { NSApp.setActivationPolicy(.accessory) }
    func applicationShouldHandleReopen(_ a: NSApplication, hasVisibleWindows: Bool) -> Bool { if !hasVisibleWindows { show("overview") }; return true }

    func applicationShouldTerminate(_ a: NSApplication) -> NSApplication.TerminateReply {
        guard let web, web.url?.absoluteString.hasPrefix(base) == true else { return .terminateNow }
        Task {
            let unsaved = try? await web.callAsyncJavaScript("return typeof drafts !== 'undefined' && drafts.size > 0", contentWorld: .page) as? Bool
            var quit = true
            if unsaved == true {
                let box = NSAlert(); box.messageText = "有提示词还没保存"; box.informativeText = "现在退出，没保存的修改会丢失。"
                box.addButton(withTitle: "取消"); box.addButton(withTitle: "仍然退出")
                quit = box.runModal() == .alertSecondButtonReturn
            }
            NSApp.reply(toApplicationShouldTerminate: quit)
        }
        return .terminateLater
    }

    // 窗口里只显示工具箱自己的页面，其他网址交给默认浏览器
    func webView(_ v: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let url = action.request.url else { return .cancel }
        // 页面上点“导出”：文字是页面自己给的，不访问网络
        if action.shouldPerformDownload && url.absoluteString.hasPrefix("blob:" + base + "/") { return .download }
        if url.absoluteString.hasPrefix(base + "/") || url.scheme == "about" { return .allow }
        openOutside(url); return .cancel
    }
    func webView(_ v: WKWebView, createWebViewWith c: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url { openOutside(url) }
        return nil
    }
    func webView(_ v: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    /// 由你选存到哪里；选了已有的文件，系统会先问要不要替换。
    func download(_ d: WKDownload, decideDestinationUsing r: URLResponse, suggestedFilename name: String) async -> URL? {
        if let folder = ProcessInfo.processInfo.environment["TOOLBOX_SAVE"] { return URL(fileURLWithPath: folder).appendingPathComponent(name) }  // 测试用
        let p = NSSavePanel(); p.nameFieldStringValue = name; p.canCreateDirectories = true; p.title = "导出会话"
        guard let window, await p.beginSheetModal(for: window) == .OK, let url = p.url else { return nil }
        try? FileManager.default.removeItem(at: url)
        return url
    }
    func openOutside(_ url: URL) { if url.scheme == "https" { NSWorkspace.shared.open(url) } }
    func webViewWebContentProcessDidTerminate(_ v: WKWebView) { v.load(URLRequest(url: URL(string: base + "/")!)) }

    nonisolated func userNotificationCenter(_ c: UNUserNotificationCenter, willPresent n: UNNotification) async -> UNNotificationPresentationOptions { [.banner, .sound] }
    nonisolated func userNotificationCenter(_ c: UNUserNotificationCenter, didReceive r: UNNotificationResponse) async {
        let app = r.notification.request.content.userInfo["app"] as? String
        await MainActor.run { show(app == "codex" ? "accounts" : "antigravity/accounts") }
    }

    @objc func reload() { web?.reload() }
    @objc func openMain() { show("overview") }

    func buildMenu() {
        let bar = NSMenu()
        func menu(_ title: String, _ items: [(String, Selector?, String)]) {
            let m = NSMenu(title: title), top = NSMenuItem()
            for (name, action, key) in items { m.addItem(name == "-" ? .separator() : NSMenuItem(title: name, action: action, keyEquivalent: key)) }
            top.submenu = m; bar.addItem(top)
        }
        menu("Wrangler Deck", [("隐藏 Wrangler Deck", #selector(NSApplication.hide(_:)), "h"), ("-", nil, ""), ("退出 Wrangler Deck", #selector(NSApplication.terminate(_:)), "q")])
        menu("编辑", [("撤销", Selector(("undo:")), "z"), ("重做", Selector(("redo:")), "Z"), ("-", nil, ""), ("剪切", #selector(NSText.cut(_:)), "x"),
                    ("拷贝", #selector(NSText.copy(_:)), "c"), ("粘贴", #selector(NSText.paste(_:)), "v"), ("全选", #selector(NSText.selectAll(_:)), "a")])
        menu("窗口", [("打开首页", #selector(openMain), "0"), ("重新载入", #selector(reload), "r"), ("最小化", #selector(NSWindow.performMiniaturize(_:)), "m"), ("关闭窗口", #selector(NSWindow.performClose(_:)), "w")])
        NSApp.mainMenu = bar
    }
}

@main enum Main {
    @MainActor static func main() {
        let app = NSApplication.shared, delegate = AppDelegate()
        app.delegate = delegate; app.setActivationPolicy(.accessory)
        withExtendedLifetime(delegate) { app.run() }
    }
}
