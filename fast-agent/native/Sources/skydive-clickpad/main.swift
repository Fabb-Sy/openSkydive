// skydive-clickpad: test-only blank window that counts the clicks it receives.
//
//   skydive-clickpad --rect x,y,w,h      (global screen points, top-left origin)
//
// Prints "ready" once the window is on screen, then for every left mouse-down inside it
// "c <CLOCK_UPTIME_RAW ns> <x> <y>" (global points). stdin: "n" replies "n <count>", "q" quits.
// Exits on stdin EOF. Used by the executor measurements as the only place real clicks land.

import AppKit

func nowNS() -> UInt64 { clock_gettime_nsec_np(CLOCK_UPTIME_RAW) }
func say(_ s: String) { FileHandle.standardOutput.write((s + "\n").data(using: .utf8)!) }

var rect = CGRect(x: 100, y: 100, width: 300, height: 300)
var args = CommandLine.arguments.dropFirst().makeIterator()
while let a = args.next() {
    if a == "--rect", let v = args.next() {
        let p = v.split(separator: ",").compactMap { Double($0) }
        if p.count == 4 { rect = CGRect(x: p[0], y: p[1], width: p[2], height: p[3]) }
    }
}

var count = 0
let mainH = NSScreen.screens.first!.frame.height

final class Pad: NSView {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) {
        count += 1
        let p = NSEvent.mouseLocation
        say("c \(nowNS()) \(p.x) \(mainH - p.y)")
    }
}

final class PadWindow: NSWindow {
    override var canBecomeKey: Bool { true }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let frame = NSRect(x: rect.minX, y: mainH - rect.maxY, width: rect.width, height: rect.height)
let win = PadWindow(contentRect: frame, styleMask: .borderless, backing: .buffered, defer: false)
win.level = .floating
win.isOpaque = true
win.hasShadow = false
win.collectionBehavior = [.canJoinAllSpaces, .stationary]
let pad = Pad(frame: NSRect(origin: .zero, size: frame.size))
pad.wantsLayer = true
pad.layer!.backgroundColor = CGColor(gray: 0.92, alpha: 1)
win.contentView = pad
win.orderFrontRegardless()

Thread.detachNewThread {
    while let line = readLine() {
        DispatchQueue.main.async {
            switch line {
            case "n": say("n \(count)")
            case "q": exit(0)
            default: say("? \(line)")
            }
        }
    }
    exit(0)
}
DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { say("ready") }
app.run()
