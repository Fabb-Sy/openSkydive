// skydive-input: listen-only event tap that reports user and synthetic input to the executor.
//
//   skydive-input            run the tap; one JSON object per line on stdout; exits on stdin EOF
//   skydive-input --check    print {"listen_access": bool} and exit (no prompt)
//   skydive-input --request  ask macOS to add this app to Input Monitoring, print access, exit
//
// First line when running: {"ready": true, "listen_access": true}. Then, per event:
//   {"t": <CGEventType>, "ts": <CGEvent timestamp>, "rx": <CLOCK_UPTIME_RAW ns at callback>,
//    "x": .., "y": .. (global points, top-left origin), "pid": <kCGEventSourceUnixProcessID>,
//    "state": <kCGEventSourceStateID>, "key": <keycode, key events only>,
//    "path": <executable of pid, sent the first time a non-zero pid appears>}
// The source pid is what tells our own (driver-posted) events from hardware input: events
// posted with CGEventPost carry the poster's pid, hardware events carry 0.
//
// Input Monitoring (kTCCServiceListenEvent) is required for key events. The helper relaunches
// itself as its own responsible process, so the grant belongs to SkydiveInput.app.

import CoreGraphics
import CShim
import Darwin
import Foundation

func nowNS() -> UInt64 { clock_gettime_nsec_np(CLOCK_UPTIME_RAW) }

let out = FileHandle.standardOutput
func emit(_ obj: [String: Any]) {
    guard let d = try? JSONSerialization.data(withJSONObject: obj) else { return }
    out.write(d)
    out.write("\n".data(using: .utf8)!)
}

func fail(_ code: Int32, _ msg: String) -> Never {
    FileHandle.standardError.write("skydive-input: \(msg)\n".data(using: .utf8)!)
    exit(code)
}

var signalSources: [DispatchSourceSignal] = []

/// Re-run this executable as its own responsible process so Input Monitoring is checked
/// against SkydiveInput.app, whatever launched it. Same scheme as skydive-capture.
func relaunchDisclaimed() -> Never {
    var attr: posix_spawnattr_t? = nil
    posix_spawnattr_init(&attr)
    _ = responsibility_spawnattrs_setdisclaim(&attr, 1)
    let exe = Bundle.main.executablePath ?? CommandLine.arguments[0]
    var env = ProcessInfo.processInfo.environment
    env["OSD_DISCLAIMED"] = "1"
    let argv = ([exe] + CommandLine.arguments.dropFirst()).map { strdup($0) } + [nil]
    let envp = env.map { strdup("\($0.key)=\($0.value)") } + [nil]
    var child: pid_t = 0
    let rc = posix_spawn(&child, exe, nil, &attr, argv, envp)
    if rc != 0 { fail(5, "posix_spawn failed: \(String(cString: strerror(rc)))") }
    for sig in [SIGTERM, SIGINT, SIGHUP] {
        signal(sig, SIG_IGN)
        let src = DispatchSource.makeSignalSource(signal: sig, queue: .global())
        src.setEventHandler { kill(child, sig) }
        src.resume()
        signalSources.append(src)
    }
    var status: Int32 = 0
    while waitpid(child, &status, 0) < 0 && errno == EINTR {}
    exit((status & 0x7f) == 0 ? (status >> 8) & 0xff : 128 + (status & 0x7f))
}

func execPath(_ pid: pid_t) -> String {
    var buf = [CChar](repeating: 0, count: 4096)
    let n = proc_pidpath(pid, &buf, UInt32(buf.count))
    return n > 0 ? String(cString: buf) : ""
}

let args = Set(CommandLine.arguments.dropFirst())
if args.contains("--check") {
    emit(["listen_access": CGPreflightListenEventAccess()])
    exit(0)
}
if getenv("OSD_DISCLAIMED") == nil { relaunchDisclaimed() }
if args.contains("--request") {
    let ok = CGPreflightListenEventAccess() || CGRequestListenEventAccess()
    emit(["listen_access": ok])
    exit(0)
}
if !CGPreflightListenEventAccess() {
    emit(["ready": false, "listen_access": false])
    fail(3, "Input Monitoring not granted to SkydiveInput.app")
}

let types: [CGEventType] = [
    .mouseMoved, .leftMouseDown, .leftMouseUp, .rightMouseDown, .rightMouseUp,
    .leftMouseDragged, .rightMouseDragged, .otherMouseDown, .otherMouseUp, .otherMouseDragged,
    .scrollWheel, .keyDown,
]
let mask = types.reduce(CGEventMask(0)) { $0 | (CGEventMask(1) << $1.rawValue) }
var seenPids = Set<pid_t>()
var tapRef: CFMachPort? = nil

let callback: CGEventTapCallBack = { _, type, event, _ in
    let rx = nowNS()
    if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
        if let t = tapRef { CGEvent.tapEnable(tap: t, enable: true) }
        emit(["tap_disabled": Int(type.rawValue), "rx": rx])
        return Unmanaged.passUnretained(event)
    }
    let pid = pid_t(truncatingIfNeeded: event.getIntegerValueField(.eventSourceUnixProcessID))
    let loc = event.location
    var o: [String: Any] = [
        "t": Int(type.rawValue), "ts": event.timestamp, "rx": rx, "x": loc.x, "y": loc.y, "pid": Int(pid),
        "state": event.getIntegerValueField(.eventSourceStateID),
    ]
    if type == .keyDown { o["key"] = event.getIntegerValueField(.keyboardEventKeycode) }
    if pid != 0 && !seenPids.contains(pid) {
        seenPids.insert(pid)
        o["path"] = execPath(pid)
    }
    emit(o)
    return Unmanaged.passUnretained(event)
}

guard let tap = CGEvent.tapCreate(
    tap: .cgSessionEventTap, place: .headInsertEventTap, options: .listenOnly,
    eventsOfInterest: mask, callback: callback, userInfo: nil)
else { fail(4, "CGEventTapCreate failed") }
tapRef = tap
let src = CFMachPortCreateRunLoopSource(nil, tap, 0)
CFRunLoopAddSource(CFRunLoopGetMain(), src, .commonModes)
CGEvent.tapEnable(tap: tap, enable: true)

Thread.detachNewThread {
    while readLine() != nil {}
    exit(0)
}
emit(["ready": true, "listen_access": true, "pid": Int(getpid())])
CFRunLoopRun()
