// Test helper: print the owner of the topmost normal window at each global point "x,y".
// Used by measure_driver.py page to refuse clicking when the benchmark window is not in front.
import CoreGraphics
let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as! [[String: Any]]
for arg in CommandLine.arguments.dropFirst() {
    let p = arg.split(separator: ",").map { Double($0)! }
    var owner = "-"
    for w in list where (w[kCGWindowLayer as String] as? Int) == 0 {
        guard let b = w[kCGWindowBounds as String] as? [String: Double] else { continue }
        if CGRect(x: b["X"]!, y: b["Y"]!, width: b["Width"]!, height: b["Height"]!).contains(CGPoint(x: p[0], y: p[1])) {
            owner = "\(w[kCGWindowOwnerName as String] ?? "?")#\(w[kCGWindowNumber as String] ?? 0)"
            break
        }
    }
    print(owner)
}
