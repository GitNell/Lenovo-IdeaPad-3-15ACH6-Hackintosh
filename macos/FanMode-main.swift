// FanMode: іконка в статус-барі з поточним режимом Fn+Q (Lenovo smart fan) з пропатченого YogaSMC.
import AppKit
import IOKit
import Carbon.HIToolbox

final class GZ {
    private var entry: io_registry_entry_t = 0
    private func find() -> io_registry_entry_t {
        var it: io_iterator_t = 0
        guard IORegistryCreateIterator(kIOMainPortDefault, kIOServicePlane, IOOptionBits(kIORegistryIterateRecursively), &it) == KERN_SUCCESS else { return 0 }
        defer { IOObjectRelease(it) }
        var found: io_registry_entry_t = 0
        while true {
            let e = IOIteratorNext(it)
            if e == 0 { break }
            var cls = [CChar](repeating: 0, count: 128)
            if found == 0, IOObjectGetClass(e, &cls) == KERN_SUCCESS, String(cString: cls) == "IdeaWMIGameZone" { found = e; continue }
            IOObjectRelease(e)
        }
        return found
    }
    func set(_ m: Int) {
        if entry == 0 { entry = find() }
        guard entry != 0 else { return }
        IORegistryEntrySetCFProperties(entry, ["SmartFanSet": m] as CFDictionary)
    }
    func mode() -> Int? {
        if entry == 0 { entry = find() }
        guard entry != 0 else { return nil }
        IORegistryEntrySetCFProperties(entry, ["SmartFanRefresh": true] as CFDictionary)
        guard let v = IORegistryEntryCreateCFProperty(entry, "SmartFanMode" as CFString, kCFAllocatorDefault, 0)?.takeRetainedValue() as? NSNumber else {
            IOObjectRelease(entry); entry = 0; return nil
        }
        return v.intValue
    }
}

final class App: NSObject, NSApplicationDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let gz = GZ()
    var last: Int? = -1
    let title = NSMenuItem(title: "", action: nil, keyEquivalent: "")

    func info(_ m: Int?) -> (String, String) {
        guard let m = m else { return ("questionmark.circle", "Невідомо (YogaSMC?)") }
        switch m {
        case 1: return ("leaf.fill", "Тихий")
        case 2: return ("dial.medium.fill", "Збалансований")
        case 3: return ("flame.fill", "Продуктивний")
        case 224: return ("bolt.fill", "Екстремальний")
        case 255: return ("slider.horizontal.3", "Власний")
        default: return ("fan", "Режим \(m)")
        }
    }
    func update() {
        let m = gz.mode()
        if let l = last, let mm = m, l == mm { return }
        if last == nil && m == nil { return }
        last = m
        let (sym, name) = info(m)
        let img = NSImage(systemSymbolName: sym, accessibilityDescription: name)
        img?.isTemplate = true
        item.button?.image = img
        item.button?.toolTip = "Режим Fn+Q: \(name)"
        title.title = "Режим Fn+Q: \(name)"
    }
    @objc func pick(_ sender: NSMenuItem) { gz.set(sender.tag); last = -1; update() }
    func cycle() {
        let cur = gz.mode() ?? 2
        let next = cur == 1 ? 2 : (cur == 2 ? 3 : 1)
        gz.set(next); last = -1; update()
    }
    // Глобальна гаряча клавіша ⌃⌥Q (Carbon, без дозволу Accessibility)
    func registerHotKey() {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let me = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(GetApplicationEventTarget(), { _, _, ud in
            Unmanaged<App>.fromOpaque(ud!).takeUnretainedValue().cycle(); return noErr
        }, 1, &spec, me, nil)
        var ref: EventHotKeyRef?
        RegisterEventHotKey(UInt32(kVK_ANSI_Q), UInt32(controlKey | optionKey), EventHotKeyID(signature: 0x464e4d44, id: 1), GetApplicationEventTarget(), 0, &ref)
    }
    func applicationDidFinishLaunching(_ n: Notification) {
        let menu = NSMenu()
        menu.addItem(title)
        menu.addItem(.separator())
        for (m, n) in [(1, "Тихий"), (2, "Збалансований"), (3, "Продуктивний")] {
            let it = NSMenuItem(title: n, action: #selector(pick(_:)), keyEquivalent: "")
            it.tag = m; it.target = self; menu.addItem(it)
        }
        let hk = NSMenuItem(title: "Перемикати: ⌃⌥Q (будь-яка клавіатура)", action: nil, keyEquivalent: "")
        hk.isEnabled = false; menu.addItem(hk)
        menu.addItem(.separator())
        menu.addItem(NSMenuItem(title: "Вийти", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"))
        item.menu = menu
        registerHotKey()
        update()
        Timer.scheduledTimer(withTimeInterval: 1.5, repeats: true) { [weak self] _ in self?.update() }
    }
}

let app = NSApplication.shared
let d = App()
app.delegate = d
app.setActivationPolicy(.accessory)
app.run()
