// skydive-capture: continuous screen capture into a POSIX shared-memory latest-frame slot.
//
// Protocol (see openskydive/streams/screen.py for the reader):
//   * The parent passes a shared-memory name with --shm. The helper creates the object,
//     writes a header, then prints exactly one JSON line on stdout ("ready").
//   * After that, stdout is switched to non-blocking and carries one 8-byte little-endian
//     sequence number per published frame. If the pipe is full the notification is dropped;
//     the helper never blocks on the reader.
//   * Frames go round-robin into `slots` buffers guarded by a per-slot seqlock generation
//     counter (odd while writing). The header's latest_seq names the newest complete frame.
//   * The helper exits (and unlinks the shared memory) when stdin reaches EOF, i.e. when
//     the parent closes it or dies, on SIGTERM/SIGINT, or when stdout breaks.

import CShim
import CoreMedia
import CoreVideo
import Foundation
import ScreenCaptureKit
import Synchronization

// MARK: - Layout (must match openskydive/streams/screen.py)

let kMagic: UInt32 = 0x4644_534F  // "OSDF"
let kVersion: UInt32 = 2
let kFourCC_BGRA: UInt32 = 0x4247_5241  // 'BGRA'
let kHeaderSlotTable = 128  // slot meta table starts here, 48 bytes per slot
let kSlotMetaSize = 48
let kPage = 16384

enum H {  // header field offsets
    static let magic = 0, version = 4, width = 8, height = 12, bytesPerRow = 16, pixelFormat = 20
    static let slotCount = 24, displayID = 28, slotOffset = 32, slotStride = 40
    static let regionX = 48, regionY = 56, regionW = 64, regionH = 72, scaleX = 80, scaleY = 88
    static let latestSeq = 96, helperPID = 104, framesSeen = 112
}

enum S {  // per-slot meta offsets
    static let gen = 0, seq = 8, displayNS = 16, publishNS = 24, arrivalNS = 32, ptsNS = 40
}

// MARK: - Small utilities

func fail(_ code: Int32, _ kind: String, _ message: String) -> Never {
    let obj: [String: Any] = ["error": kind, "message": message]
    if let d = try? JSONSerialization.data(withJSONObject: obj) {
        FileHandle.standardError.write(d)
        FileHandle.standardError.write("\n".data(using: .utf8)!)
    }
    exit(code)
}

func nowNS() -> UInt64 { clock_gettime_nsec_np(CLOCK_UPTIME_RAW) }

var timebase = mach_timebase_info_data_t()
func machToNS(_ t: UInt64) -> UInt64 {
    if timebase.denom == 0 { mach_timebase_info(&timebase) }
    return t * UInt64(timebase.numer) / UInt64(timebase.denom)
}

struct Options {
    var shm = ""
    var display: String = "main"
    var rect: CGRect? = nil  // global screen points, top-left origin
    var fps = 60
    var scale: Double? = nil  // output pixels per point; default = display's native backing scale
    var cursor = false
    var slots = 3
    var synthetic: (Int, Int)? = nil  // generate frames without ScreenCaptureKit (tests)
    var listDisplays = false
}

func parseArgs() -> Options {
    var o = Options()
    var it = CommandLine.arguments.dropFirst().makeIterator()
    func next(_ flag: String) -> String {
        guard let v = it.next() else { fail(2, "usage", "missing value for \(flag)") }
        return v
    }
    while let a = it.next() {
        switch a {
        case "--shm": o.shm = next(a)
        case "--display": o.display = next(a)
        case "--rect":
            let p = next(a).split(separator: ",").compactMap { Double($0) }
            guard p.count == 4, p[2] > 0, p[3] > 0 else { fail(2, "usage", "--rect wants x,y,w,h") }
            o.rect = CGRect(x: p[0], y: p[1], width: p[2], height: p[3])
        case "--fps": o.fps = Int(next(a)) ?? 0
        case "--scale": o.scale = Double(next(a))
        case "--cursor": o.cursor = true
        case "--slots": o.slots = Int(next(a)) ?? 0
        case "--synthetic":
            let p = next(a).split(separator: "x").compactMap { Int($0) }
            guard p.count == 2 else { fail(2, "usage", "--synthetic wants WxH") }
            o.synthetic = (p[0], p[1])
        case "--list-displays": o.listDisplays = true
        default: fail(2, "usage", "unknown argument \(a)")
        }
    }
    if !o.listDisplays {
        if o.shm.isEmpty { fail(2, "usage", "--shm is required") }
        if o.fps < 1 || o.fps > 1000 { fail(2, "usage", "--fps must be 1...1000") }
        if o.slots < 2 || o.slots > 8 { fail(2, "usage", "--slots must be 2...8") }
    }
    return o
}

// MARK: - Displays (CoreGraphics; needs no Screen Recording permission)

func activeDisplays() -> [CGDirectDisplayID] {
    var ids = [CGDirectDisplayID](repeating: 0, count: 16)
    var n: UInt32 = 0
    CGGetActiveDisplayList(16, &ids, &n)
    return Array(ids.prefix(Int(n)))
}

func displayInfo(_ id: CGDirectDisplayID) -> [String: Any] {
    let b = CGDisplayBounds(id)
    let mode = CGDisplayCopyDisplayMode(id)
    return [
        "id": id, "main": CGDisplayIsMain(id) != 0,
        "x": b.origin.x, "y": b.origin.y, "width": b.width, "height": b.height,
        "pixel_width": mode?.pixelWidth ?? 0, "pixel_height": mode?.pixelHeight ?? 0,
        "refresh_hz": mode?.refreshRate ?? 0,
    ]
}

func resolveDisplay(_ o: Options) -> CGDirectDisplayID {
    let ids = activeDisplays()
    if o.display == "main" {
        if let r = o.rect {  // pick the display that contains the region's centre
            let c = CGPoint(x: r.midX, y: r.midY)
            if let id = ids.first(where: { CGDisplayBounds($0).contains(c) }) { return id }
        }
        return CGMainDisplayID()
    }
    guard let v = UInt32(o.display), ids.contains(v) else {
        fail(2, "usage", "unknown display \(o.display); active: \(ids)")
    }
    return v
}

// MARK: - Shared memory frame slot

final class FrameSlot {
    let base: UnsafeMutableRawPointer
    let size: Int
    let name: String
    let width: Int, height: Int, bytesPerRow: Int, slots: Int, slotOffset: Int, slotStride: Int
    private var seq: UInt64 = 0
    private var notifyFD: Int32 = -1

    init(name: String, width: Int, height: Int, slots: Int, displayID: UInt32, region: CGRect,
         scaleX: Double, scaleY: Double)
    {
        self.name = name
        self.width = width
        self.height = height
        self.bytesPerRow = width * 4
        self.slots = slots
        self.slotOffset = kPage
        self.slotStride = (bytesPerRow * height + kPage - 1) / kPage * kPage
        self.size = slotOffset + slotStride * slots
        precondition(kHeaderSlotTable + kSlotMetaSize * slots <= slotOffset)

        let fd = shm_open_wrapper(name, O_CREAT | O_EXCL | O_RDWR, 0o600)
        if fd < 0 { fail(5, "shm", "shm_open(\(name)) failed: \(String(cString: strerror(errno)))") }
        if ftruncate(fd, off_t(size)) != 0 {
            shm_unlink(name)
            fail(5, "shm", "ftruncate failed: \(String(cString: strerror(errno)))")
        }
        guard let p = mmap(nil, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0), p != MAP_FAILED else {
            shm_unlink(name)
            fail(5, "shm", "mmap failed: \(String(cString: strerror(errno)))")
        }
        close(fd)
        base = p
        memset(base, 0, kPage)
        put32(H.magic, kMagic)
        put32(H.version, kVersion)
        put32(H.width, UInt32(width))
        put32(H.height, UInt32(height))
        put32(H.bytesPerRow, UInt32(bytesPerRow))
        put32(H.pixelFormat, kFourCC_BGRA)
        put32(H.slotCount, UInt32(slots))
        put32(H.displayID, displayID)
        put64(H.slotOffset, UInt64(slotOffset))
        put64(H.slotStride, UInt64(slotStride))
        putF(H.regionX, region.origin.x)
        putF(H.regionY, region.origin.y)
        putF(H.regionW, region.width)
        putF(H.regionH, region.height)
        putF(H.scaleX, scaleX)
        putF(H.scaleY, scaleY)
        put32(H.helperPID, UInt32(getpid()))
        atomicMemoryFence(ordering: .sequentiallyConsistent)
    }

    func put32(_ off: Int, _ v: UInt32) { base.storeBytes(of: v.littleEndian, toByteOffset: off, as: UInt32.self) }
    func put64(_ off: Int, _ v: UInt64) { base.storeBytes(of: v.littleEndian, toByteOffset: off, as: UInt64.self) }
    func get64(_ off: Int) -> UInt64 { UInt64(littleEndian: base.load(fromByteOffset: off, as: UInt64.self)) }
    func putF(_ off: Int, _ v: Double) { put64(off, v.bitPattern) }

    func startNotifying() {
        notifyFD = STDOUT_FILENO
        let flags = fcntl(notifyFD, F_GETFL)
        _ = fcntl(notifyFD, F_SETFL, flags | O_NONBLOCK)
    }

    /// Publish one frame. `fill` writes `height` rows of `bytesPerRow` bytes into the slot.
    /// Called from one serial queue only.
    func publish(displayNS: UInt64, arrivalNS: UInt64, ptsNS: UInt64, framesSeen: UInt64,
                 fill: (UnsafeMutableRawPointer) -> Void)
    {
        seq &+= 1
        let slot = Int((seq - 1) % UInt64(slots))
        let meta = kHeaderSlotTable + slot * kSlotMetaSize
        let gen = get64(meta + S.gen)
        put64(meta + S.gen, gen &+ 1)  // odd: slot is being written
        atomicMemoryFence(ordering: .sequentiallyConsistent)
        fill(base + slotOffset + slot * slotStride)
        put64(meta + S.seq, seq)
        put64(meta + S.displayNS, displayNS)
        put64(meta + S.arrivalNS, arrivalNS)
        put64(meta + S.ptsNS, ptsNS)
        put64(meta + S.publishNS, nowNS())
        atomicMemoryFence(ordering: .releasing)
        put64(meta + S.gen, gen &+ 2)  // even: slot is stable
        put64(H.framesSeen, framesSeen)
        atomicMemoryFence(ordering: .releasing)
        put64(H.latestSeq, seq)
        if notifyFD >= 0 {
            var s = seq.littleEndian
            let n = write(notifyFD, &s, 8)
            if n < 0 && errno == EPIPE { terminate(0) }  // reader is gone
            // EAGAIN: the reader is not draining; dropping the wake-up is fine.
        }
    }

    func unlink() { shm_unlink(name) }
}

func shm_open_wrapper(_ name: String, _ oflag: Int32, _ mode: mode_t) -> Int32 {
    name.withCString { osd_shm_open($0, oflag, mode) }
}

// MARK: - Lifecycle

var slotRef: FrameSlot? = nil
var streamRef: SCStream? = nil

func terminate(_ code: Int32) -> Never {
    slotRef?.unlink()
    exit(code)
}

func installExitWatchers() {
    signal(SIGPIPE, SIG_IGN)
    for sig in [SIGTERM, SIGINT, SIGHUP] {
        signal(sig, SIG_IGN)
        let src = DispatchSource.makeSignalSource(signal: sig, queue: .main)
        src.setEventHandler { terminate(0) }
        src.resume()
        signalSources.append(src)
    }
    // The parent never writes to stdin; EOF means it closed the pipe or died.
    Thread.detachNewThread {
        var buf = [UInt8](repeating: 0, count: 256)
        while read(STDIN_FILENO, &buf, buf.count) > 0 {}
        terminate(0)
    }
}
var signalSources: [DispatchSourceSignal] = []

func announceReady(_ slot: FrameSlot, extra: [String: Any]) {
    var obj: [String: Any] = [
        "ready": true, "shm": slot.name, "size": slot.size, "width": slot.width, "height": slot.height,
        "pid": Int(getpid()),
    ]
    for (k, v) in extra { obj[k] = v }
    let d = try! JSONSerialization.data(withJSONObject: obj)
    var line = d
    line.append(0x0A)
    line.withUnsafeBytes { p in _ = write(STDOUT_FILENO, p.baseAddress, p.count) }
    slot.startNotifying()
}

// MARK: - ScreenCaptureKit stream

final class Output: NSObject, SCStreamOutput, SCStreamDelegate {
    let slot: FrameSlot
    var seen: UInt64 = 0
    init(slot: FrameSlot) { self.slot = slot }

    func stream(_ stream: SCStream, didOutputSampleBuffer sb: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, sb.isValid,
            let arr = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]],
            let info = arr.first,
            let raw = info[.status] as? Int, SCFrameStatus(rawValue: raw) == .complete,
            let pb = sb.imageBuffer
        else { return }
        let arrivalNS = nowNS()
        seen &+= 1
        // displayTime: mach_absolute_time ticks attached by ScreenCaptureKit. The presentation
        // timestamp is on the host clock (also mach_absolute_time based).
        let displayNS = (info[.displayTime] as? UInt64).map(machToNS) ?? 0
        let pts = CMSampleBufferGetPresentationTimeStamp(sb)
        let ptsNS = pts.isValid ? UInt64(CMTimeConvertScale(pts, timescale: 1_000_000_000, method: .default).value) : 0
        CVPixelBufferLockBaseAddress(pb, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pb, .readOnly) }
        guard let src = CVPixelBufferGetBaseAddress(pb) else { return }
        let srcBPR = CVPixelBufferGetBytesPerRow(pb)
        let rows = min(CVPixelBufferGetHeight(pb), slot.height)
        let rowBytes = min(CVPixelBufferGetWidth(pb), slot.width) * 4
        let dstBPR = slot.bytesPerRow
        slot.publish(displayNS: displayNS, arrivalNS: arrivalNS, ptsNS: ptsNS, framesSeen: seen) { dst in
            if srcBPR == dstBPR && rowBytes == dstBPR {
                memcpy(dst, src, rows * dstBPR)
            } else {
                for r in 0..<rows { memcpy(dst + r * dstBPR, src + r * srcBPR, rowBytes) }
            }
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        fail(4, "stream", "stream stopped: \(error.localizedDescription)")
    }
}

/// What the user must allow: the app bundle when running from one, else the resolved executable.
func grantTarget() -> String {
    let b = Bundle.main.bundleURL.resolvingSymlinksInPath()
    if b.pathExtension == "app" { return "\(b.path) (\(Bundle.main.bundleIdentifier ?? "?"))" }
    return URL(fileURLWithPath: Bundle.main.executablePath ?? CommandLine.arguments[0]).resolvingSymlinksInPath().path
}

func runCapture(_ o: Options) async {
    let displayID = resolveDisplay(o)
    let content: SCShareableContent
    do {
        content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
    } catch {
        // Adds this binary to System Settings > Privacy & Security > Screen Recording
        // (and shows the system prompt the first time).
        _ = CGRequestScreenCaptureAccess()
        fail(3, "permission",
             "ScreenCaptureKit refused (\(error.localizedDescription)). Grant Screen Recording to \(grantTarget()) in System Settings > Privacy & Security > Screen & System Audio Recording, then retry.")
    }
    guard let display = content.displays.first(where: { $0.displayID == displayID }) else {
        fail(2, "usage", "display \(displayID) not offered by ScreenCaptureKit")
    }
    let bounds = CGDisplayBounds(displayID)  // global points, top-left origin
    var region = bounds
    if let r = o.rect {
        region = r.intersection(bounds)
        if region.isNull || region.width < 1 || region.height < 1 {
            fail(2, "usage", "rect \(r) is not inside display \(displayID) \(bounds)")
        }
    }
    let filter = SCContentFilter(display: display, excludingWindows: [])
    let scale = o.scale ?? Double(filter.pointPixelScale)
    let w = Int((region.width * scale).rounded())
    let h = Int((region.height * scale).rounded())

    let cfg = SCStreamConfiguration()
    cfg.width = w
    cfg.height = h
    if o.rect != nil {
        cfg.sourceRect = CGRect(x: region.minX - bounds.minX, y: region.minY - bounds.minY,
                                width: region.width, height: region.height)
    }
    cfg.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(o.fps))
    cfg.pixelFormat = kCVPixelFormatType_32BGRA
    cfg.showsCursor = o.cursor
    cfg.queueDepth = 3
    cfg.capturesAudio = false

    let slot = FrameSlot(name: o.shm, width: w, height: h, slots: o.slots, displayID: displayID,
                         region: region, scaleX: Double(w) / region.width, scaleY: Double(h) / region.height)
    slotRef = slot
    let out = Output(slot: slot)
    let stream = SCStream(filter: filter, configuration: cfg, delegate: out)
    let q = DispatchQueue(label: "skydive.capture", qos: .userInteractive)
    do {
        try stream.addStreamOutput(out, type: .screen, sampleHandlerQueue: q)
        try await stream.startCapture()
    } catch {
        slot.unlink()
        fail(3, "permission",
             "startCapture failed (\(error.localizedDescription)). Screen Recording may be missing for the launching app.")
    }
    streamRef = stream
    outputRef = out
    announceReady(slot, extra: ["display": displayID, "fps": o.fps, "source": "screencapturekit", "pixel_format": "BGRA"])
}
var outputRef: Output? = nil

// Synthetic source: same slot and protocol, frames filled with the low byte of the sequence number.
func runSynthetic(_ o: Options, _ w: Int, _ h: Int) {
    let region = CGRect(x: 0, y: 0, width: w, height: h)
    let slot = FrameSlot(name: o.shm, width: w, height: h, slots: o.slots, displayID: 0,
                         region: region, scaleX: 1, scaleY: 1)
    slotRef = slot
    let q = DispatchQueue(label: "skydive.synthetic", qos: .userInteractive)
    let timer = DispatchSource.makeTimerSource(flags: .strict, queue: q)
    var n: UInt64 = 0
    timer.schedule(deadline: .now(), repeating: .nanoseconds(1_000_000_000 / o.fps), leeway: .nanoseconds(0))
    timer.setEventHandler {
        n &+= 1
        let v = Int32(n & 0xFF)
        let t = nowNS()
        slot.publish(displayNS: t, arrivalNS: t, ptsNS: t, framesSeen: n) { dst in memset(dst, v, slot.bytesPerRow * slot.height) }
    }
    announceReady(slot, extra: ["display": 0, "fps": o.fps, "source": "synthetic"])
    timer.resume()
    syntheticTimer = timer
}
var syntheticTimer: DispatchSourceTimer? = nil

// MARK: - Main

/// Re-run this executable as its own responsible process (see CShim) and wait for it.
/// Screen Recording is then granted to skydive-capture itself, whatever launched it.
/// The child inherits stdin/stdout/stderr, so the protocol is unchanged.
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
    if rc != 0 { fail(5, "spawn", "posix_spawn failed: \(String(cString: strerror(rc)))") }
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

let opts = parseArgs()
if opts.listDisplays {
    let d = try! JSONSerialization.data(withJSONObject: activeDisplays().map(displayInfo))
    FileHandle.standardOutput.write(d)
    FileHandle.standardOutput.write("\n".data(using: .utf8)!)
    exit(0)
}
if opts.synthetic == nil && getenv("OSD_DISCLAIMED") == nil { relaunchDisclaimed() }
installExitWatchers()
if let (w, h) = opts.synthetic {
    runSynthetic(opts, w, h)
} else {
    Task { await runCapture(opts) }
}
dispatchMain()
