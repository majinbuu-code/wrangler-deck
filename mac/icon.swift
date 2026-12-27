// 生成各种尺寸的软件图标。32 像素以下用竖条更少的简化版，不然会糊成一团
import AppKit
let a = CommandLine.arguments, big = NSImage(contentsOfFile: a[1])!, small = NSImage(contentsOfFile: a[2])!
try! FileManager.default.createDirectory(atPath: a[3], withIntermediateDirectories: true)
for size in [16, 32, 128, 256, 512] { for scale in [1, 2] {
    let n = size * scale
    let r = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: n, pixelsHigh: n, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: r); NSGraphicsContext.current!.imageInterpolation = .high
    (n <= 32 ? small : big).draw(in: NSRect(x: 0, y: 0, width: n, height: n))
    NSGraphicsContext.restoreGraphicsState()
    try! r.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "\(a[3])/icon_\(size)x\(size)\(scale == 2 ? "@2x" : "").png"))
} }
