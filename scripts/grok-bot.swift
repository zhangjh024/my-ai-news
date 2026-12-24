// Grok Bot desktop bridge, checked against Grok Bot 1.13.1 on 2026-12-19.
// Use only the dedicated single-person chat and never approve a card.
//
// Sending writes the prompt into the input box through accessibility, compares it, then presses send.
// Reading presses the copy button of the reply's code block: the app renders only the lines of a long
// code block that are on screen, so the accessibility tree never holds the whole JSON. The user's
// pasteboard is saved first and put back right after the copy.
// The copy button does nothing while another app is active, and one send press was ignored that way,
// so Grok Bot comes to the front for a moment when needed and the previous app is reactivated.
import AppKit
import ApplicationServices

func property(_ element: AXUIElement, _ key: String) -> CFTypeRef? {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, key as CFString, &value) == .success else { return nil }
    return value
}

func string(_ element: AXUIElement, _ key: String) -> String {
    property(element, key) as? String ?? ""
}

func children(_ element: AXUIElement) -> [AXUIElement] {
    property(element, "AXChildren") as? [AXUIElement] ?? []
}

func role(_ element: AXUIElement) -> String { string(element, "AXRole") }
func label(_ element: AXUIElement) -> String { string(element, "AXDescription") }

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

let bot = "my-ai-news X"
guard CommandLine.arguments.count == 3, ["send", "read"].contains(CommandLine.arguments[1]) else {
    fail("请通过 ./news gather 调用")
}
let request = CommandLine.arguments[2]
guard request.range(of: "^[0-9a-f]{32}$", options: .regularExpression) != nil else {
    fail("缺少 X 任务编号")
}
guard AXIsProcessTrusted() else { fail("运行终端没有 macOS 辅助功能权限") }
let apps = NSRunningApplication.runningApplications(withBundleIdentifier: "com.anysphere.sand")
guard apps.count == 1, let app = apps.first else { fail("请先打开并登录 Grok Bot") }
let ax = AXUIElementCreateApplication(app.processIdentifier)
AXUIElementSetMessagingTimeout(ax, 2)

func find(_ element: AXUIElement, depth: Int, match: (AXUIElement) -> Bool) -> AXUIElement? {
    if match(element) { return element }
    if depth <= 0 { return nil }
    for child in children(element) {
        if let value = find(child, depth: depth - 1, match: match) { return value }
    }
    return nil
}

func findAll(_ element: AXUIElement, depth: Int, match: (AXUIElement) -> Bool) -> [AXUIElement] {
    let own = match(element) ? [element] : []
    return depth <= 0 ? own : own + children(element).flatMap { findAll($0, depth: depth - 1, match: match) }
}

func blank(_ text: String) -> Bool { text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

func wait(_ seconds: Double, until done: () -> Bool) -> Bool {
    let end = Date().addingTimeInterval(seconds)
    while !done() {
        if Date() > end { return false }
        Thread.sleep(forTimeInterval: 0.1)
    }
    return true
}

// One look at the main window. The app drops its accessibility tree when nobody reads it for a while
// and rebuilds it on the next query, so the first answers after a pause can be empty. A dialog in the
// page hides the sidebar and chat. It is never closed here: it may be an approval card.
func lookup() -> (root: AXUIElement?, problem: String?) {
    if app.isTerminated { fail("Grok Bot 已退出") }
    let windows = (property(ax, "AXWindows") as? [AXUIElement] ?? []).filter { string($0, "AXTitle") == "Grok Bot" }
    guard windows.count == 1 else { return (nil, nil) }
    if property(windows[0], "AXMinimized") as? Bool == true { return (nil, "请把 Grok Bot 主窗口留在桌面上，不要最小化") }
    let page = find(windows[0], depth: 9, match: { role($0) == "AXWebArea" })
    if let dialog = page.flatMap({ children($0).first { string($0, "AXSubrole") == "AXApplicationDialog" } }) {
        let name = label(dialog).isEmpty ? "一个" : "「\(label(dialog))」"
        return (nil, "Grok Bot 里开着\(name)窗口，请关掉后再运行")
    }
    let root = find(windows[0], depth: 10, match: { string($0, "AXDOMIdentifier") == "root" })
    let parts = root.map(children) ?? []
    let ready = parts.contains { label($0) == "Bot" } && parts.contains { string($0, "AXSubrole") == "AXLandmarkMain" }
    return (ready ? root : nil, nil)
}

func root() -> AXUIElement {
    var last: (root: AXUIElement?, problem: String?) = (nil, nil)
    guard wait(5, until: { last = lookup(); return last.root != nil }), let root = last.root else {
        fail(last.problem ?? "请打开 Grok Bot 主窗口和侧边栏，检查登录和辅助功能权限")
    }
    return root
}

func openChat(_ root: AXUIElement) -> AXUIElement? {
    children(root).first { string($0, "AXSubrole") == "AXLandmarkMain" }
}

// The open chat, only if it is the dedicated one.
func conversation(_ root: AXUIElement) -> AXUIElement? {
    guard let panel = openChat(root), string(panel, "AXTitle") == bot,
          let heading = find(panel, depth: 4, match: { role($0) == "AXHeading" }),
          label(heading) == bot || string(heading, "AXTitle") == bot else { return nil }
    return panel
}

func boxes(_ panel: AXUIElement) -> [AXUIElement] {
    findAll(panel, depth: 14, match: { role($0) == "AXTextArea" && ["提示词", "Prompt"].contains(label($0)) })
}

func composer(_ panel: AXUIElement) -> AXUIElement {
    let found = boxes(panel)
    guard found.count == 1 else { fail("无法识别 Grok Bot 输入框") }
    return found[0]
}

func sendButton(_ panel: AXUIElement) -> AXUIElement? {
    find(panel, depth: 14, match: { role($0) == "AXButton" && ["发送消息", "Send message"].contains(label($0)) })
}

// Switch to the dedicated chat through its sidebar entry. Never leave a draft behind in another chat.
func openDedicated() -> AXUIElement {
    let top = root()
    if let panel = conversation(top) { return panel }
    if let other = openChat(top), boxes(other).contains(where: { !blank(string($0, "AXValue")) }) {
        fail("当前打开的对话有草稿，没有切换。请手动打开 my-ai-news X")
    }
    // The entry reads "my-ai-news X, 未读动态" while it has unread replies.
    let entries = children(top).filter { label($0) == "Bot" }.flatMap { sidebar in
        findAll(sidebar, depth: 12, match: {
            role($0) == "AXButton" && (label($0) == bot || label($0).hasPrefix(bot + ","))
        })
    }
    guard entries.count == 1 else { fail("侧边栏里找不到唯一的 my-ai-news X，请把它置顶或滚到可见位置") }
    AXUIElementPerformAction(entries[0], kAXPressAction as CFString)
    var panel: AXUIElement?
    guard wait(5, until: { panel = conversation(root()); return panel != nil }), let panel else {
        fail("没能打开专用对话 my-ai-news X")
    }
    return panel
}

func frontPid() -> pid_t {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(AXUIElementCreateSystemWide(), kAXFocusedApplicationAttribute as CFString,
                                        &value) == .success, let value, CFGetTypeID(value) == AXUIElementGetTypeID()
    else { return 0 }
    var pid: pid_t = 0
    AXUIElementGetPid(value as! AXUIElement, &pid)
    return pid
}

// Bring Grok Bot to the front for one action, then give the focus back if nobody moved it meanwhile.
// Keys the user types during the switch go to Grok Bot. The target button takes the keyboard focus
// first, so a stray Space or Return repeats the same press instead of opening something else.
func inFront<T>(_ target: AXUIElement, _ action: () -> T) -> T {
    let pid = app.processIdentifier
    let previous = frontPid()
    AXUIElementSetAttributeValue(target, "AXFocused" as CFString, kCFBooleanTrue)
    if previous != pid {
        _ = app.activate(options: [])
        guard wait(2, until: { frontPid() == pid }) else { fail("无法把 Grok Bot 切到前台") }
    }
    let result = action()
    if previous != pid, previous > 0, frontPid() == pid {
        _ = NSRunningApplication(processIdentifier: previous)?.activate(options: [])
    }
    return result
}

func log(_ panel: AXUIElement) -> AXUIElement? {
    find(panel, depth: 8, match: { ["对话记录", "Conversation history", "Chat history"].contains(label($0)) })
}

// Rendered rows only: the app keeps rows and code lines that are off screen out of the tree.
func replies(_ panel: AXUIElement) -> [AXUIElement] {
    guard let log = log(panel) else { return [] }
    return children(log).flatMap(children).filter { string($0, "AXTitle").hasPrefix(bot + " ") }
}

func copyButtons(_ row: AXUIElement) -> [AXUIElement] {
    findAll(row, depth: 16, match: { role($0) == "AXButton" && ["复制代码", "Copy code"].contains(label($0)) })
}

var sentRows = Set<String>()

func send() {
    let prompt = String(decoding: FileHandle.standardInput.readDataToEndOfFile(), as: UTF8.self)
    guard prompt.contains(request) else { fail("提示词里没有本次任务编号，未发送") }
    let panel = openDedicated()
    let box = composer(panel)
    guard blank(string(box, "AXValue")), sendButton(panel) == nil else {
        fail("输入框已有草稿或附件，未覆盖")
    }
    if let log = log(panel), !findAll(log, depth: 30, match: {
        string($0, "AXValue").contains(request) || string($0, "AXTitle").contains(request)
    }).isEmpty {
        fail("对话里已有同编号任务，未重发")
    }
    // Grok Bot 1.13.1 shows no busy state. Older replies that are on screen now are skipped when reading.
    sentRows = Set(replies(panel).map { string($0, "AXTitle") })
    guard AXUIElementSetAttributeValue(box, "AXValue" as CFString, prompt as CFString) == .success else {
        fail("无法写入 Grok Bot 输入框")
    }
    let written = prompt.trimmingCharacters(in: .newlines)
    func ready(_ panel: AXUIElement) -> Bool {
        let found = boxes(panel)
        return found.count == 1 && string(found[0], "AXValue").trimmingCharacters(in: .newlines) == written
    }
    func cleared(_ panel: AXUIElement) -> Bool {
        let found = boxes(panel)
        return found.count == 1 && blank(string(found[0], "AXValue"))
    }
    Thread.sleep(forTimeInterval: 0.5)
    guard let current = conversation(root()), ready(current), let button = sendButton(current) else {
        fail("输入框或内容不一致，未发送，请检查草稿")
    }
    // The press usually works in the background. Once it was ignored while Grok Bot stayed behind, so
    // press again in front, only if the same draft is still waiting.
    if AXUIElementPerformAction(button, kAXPressAction as CFString) == .success,
       wait(2, until: { cleared(current) }) { return }
    let pressed: Bool? = inFront(button) {
        if wait(0.3, until: { cleared(current) }) { return true }
        guard ready(current), let again = sendButton(current) else { return cleared(current) ? true : nil }
        return AXUIElementPerformAction(again, kAXPressAction as CFString) == .success
            && wait(3, until: { cleared(current) })
    }
    guard let pressed else { fail("发送前输入框内容变了，未发送，请检查草稿") }
    guard pressed || wait(7, until: { cleared(current) }) else {
        fail("发送状态不明，草稿可能还在输入框里。请核对任务编号，勿自动重发")
    }
}

// Copy one code block and put the user's pasteboard back exactly as it was.
func copyCode(_ button: AXUIElement) -> String? {
    let board = NSPasteboard.general
    let saved = (board.pasteboardItems ?? []).map { item in
        item.types.compactMap { type in item.data(forType: type).map { (type, $0) } }
    }
    let count = board.changeCount
    let changed: Bool = inFront(button) {
        AXUIElementPerformAction(button, kAXPressAction as CFString) == .success
            && wait(3, until: { board.changeCount != count })
    }
    guard changed else { return nil }
    let text = board.string(forType: .string)
    board.clearContents()
    board.writeObjects(saved.map { pairs in
        let item = NSPasteboardItem()
        for (type, data) in pairs { item.setData(data, forType: type) }
        return item
    })
    return text
}

if CommandLine.arguments[1] == "send" { send() } else { _ = openDedicated() }

// Copy each new reply with a code block once it has stayed the same for one poll, newest first.
// While waiting, never switch chats or stop for a dialog: wait until the dedicated chat is back.
var checked = [String: String]()
var previous = [String: String]()
while true {
    if let root = lookup().root, let panel = conversation(root) {
        for row in replies(panel).reversed() {
            let title = string(row, "AXTitle")
            let buttons = copyButtons(row)
            guard !sentRows.contains(title), !buttons.isEmpty else { continue }
            let mark = findAll(row, depth: 4, match: { !string($0, "AXTitle").isEmpty })
                .map { string($0, "AXTitle") }.joined(separator: "\n") + "#\(buttons.count)"
            guard checked[title] != mark else { continue }
            guard previous[title] == mark else {
                previous[title] = mark
                continue
            }
            checked[title] = mark
            for button in buttons.reversed() {
                guard let text = copyCode(button),
                      let json = try? JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any],
                      json["request"] as? String == request else { continue }
                print(text)
                exit(0)
            }
        }
    }
    Thread.sleep(forTimeInterval: 2)
}
