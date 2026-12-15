// skydive-flipwin: test-only borderless window that changes colour on command.
//
//   skydive-flipwin --rect x,y,w,h      (global screen points, top-left origin)
//
// stdin commands, one per line:
//   c RRGGBB   set the colour; replies "t <ns_before> <ns_after>" (CLOCK_UPTIME_RAW), where
//              ns_before is taken just before the layer change and ns_after after the
//              transaction was flushed to the window server.
//   a 1|0      animate: change colour on every display refresh (for frame-rate tests).
//   a 2        animate from a 250 Hz timer instead (does not depend on display-link pacing).
//   n          reply "n <colour changes so far>".
//   q          quit.
// Prints "ready" once the window is on screen. Exits on stdin EOF.

import AppKit
import QuartzCore

func nowNS() -> UInt64 { clock_gettime_nsec_np(CLOCK_UPTIME_RAW) }
func say(_ s: String) {
    FileHandle.standardOutput.write((s + "\n").data(using: .utf8)!)
}

func color(_ hex: Substring) -> CGColor {
    let v = UInt32(hex, radix: 16) ?? 0
    return CGColor(srgbRed: CGFloat((v >> 16) & 0xFF) / 255, green: CGFloat((v >> 8) & 0xFF) / 255,
                   blue: CGFloat(v & 0xFF) / 255, alpha: 1)
}

var rect = CGRect(x: 100, y: 100, width: 200, height: 200)
var args = CommandLine.arguments.dropFirst().makeIterator()
while let a = args.next() {
    if a == "--rect", let v = args.next() {
        let p = v.split(separator: ",").compactMap { Double($0) }
        if p.count == 4 { rect = CGRect(x: p[0], y: p[1], width: p[2], height: p[3]) }
    }
}

final class View: NSView {
    var link: CADisplayLink?
    var timer: Timer?
    var tick = false
    var steps = 0
    func setColor(_ c: CGColor) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        layer!.backgroundColor = c
        CATransaction.commit()
        CATransaction.flush()
    }
    func animate(_ on: Bool) {
        animate(on ? 1 : 0)
    }
    func animate(_ mode: Int) {
        link?.invalidate()
        link = nil
        timer?.invalidate()
        timer = nil
        if mode == 1 {
            link = displayLink(target: self, selector: #selector(step))
            link!.add(to: .main, forMode: .common)
        } else if mode == 2 {
            timer = Timer(timeInterval: 0.004, repeats: true) { [weak self] _ in self?.step() }
            RunLoop.main.add(timer!, forMode: .common)
        }
    }
    @objc func step() {
        tick.toggle()
        steps += 1
        setColor(tick ? CGColor(srgbRed: 1, green: 0, blue: 0, alpha: 1) : CGColor(srgbRed: 0, green: 0, blue: 1, alpha: 1))
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
// Cocoa uses a bottom-left origin anchored at the main display.
let mainH = NSScreen.screens.first!.frame.height
let frame = NSRect(x: rect.minX, y: mainH - rect.maxY, width: rect.width, height: rect.height)
let win = NSWindow(contentRect: frame, styleMask: .borderless, backing: .buffered, defer: false)
win.level = .floating
win.isOpaque = true
win.hasShadow = false
win.ignoresMouseEvents = true
win.collectionBehavior = [.canJoinAllSpaces, .stationary]
let view = View(frame: NSRect(origin: .zero, size: frame.size))
view.wantsLayer = true
view.layer!.backgroundColor = CGColor(gray: 0, alpha: 1)
win.contentView = view
win.orderFrontRegardless()

Thread.detachNewThread {
    while let line = readLine() {
        let parts = line.split(separator: " ")
        guard let cmd = parts.first else { continue }
        DispatchQueue.main.async {
            switch cmd {
            case "c" where parts.count == 2:
                let c = color(parts[1])
                let t0 = nowNS()
                view.setColor(c)
                say("t \(t0) \(nowNS())")
            case "a" where parts.count == 2: view.animate(Int(parts[1]) ?? 0)
            case "n": say("n \(view.steps)")
            case "q": exit(0)
            default: say("? \(line)")
            }
        }
    }
    exit(0)
}
DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { say("ready") }
app.run()
