// swift-tools-version:6.0
import PackageDescription

let package = Package(
    name: "openskydive-native",
    platforms: [.macOS(.v15)],
    targets: [
        // Continuous ScreenCaptureKit capture into a POSIX shared-memory latest-frame slot.
        .target(name: "CShim", path: "Sources/CShim"),
        .executableTarget(name: "skydive-capture", dependencies: ["CShim"], path: "Sources/skydive-capture"),
        // Test-only window that flips colours on command; used by the end-to-end latency check.
        .executableTarget(name: "skydive-flipwin", path: "Sources/skydive-flipwin"),
        // Listen-only event tap for the executor's stop rules (user mouse / Esc).
        .executableTarget(name: "skydive-input", dependencies: ["CShim"], path: "Sources/skydive-input"),
        // Test-only blank window that counts the clicks it receives (executor measurements).
        .executableTarget(name: "skydive-clickpad", path: "Sources/skydive-clickpad"),
    ],
    swiftLanguageModes: [.v5]
)
