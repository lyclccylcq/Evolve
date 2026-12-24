import Foundation
import CoreGraphics

/// SVG commands used by the bundled Android artwork, in the original viewBox.
enum VectorPath {
    private static let tokens = try! NSRegularExpression(pattern: #"[a-zA-Z]|[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)"#)

    static func make(_ text: String) -> CGPath {
        let path = CGMutablePath()
        let source = text as NSString
        let parts = tokens.matches(in:text, range:NSRange(location:0,length:source.length)).map { source.substring(with:$0.range) }
        var index = 0
        var cmd = "M"
        var control: CGPoint?
        func read() -> CGFloat {
            guard index < parts.count else { return 0 }
            defer { index += 1 }
            return CGFloat(Double(parts[index]) ?? 0)
        }
        while index < parts.count {
            if parts[index].first?.isLetter == true { cmd = parts[index]; index += 1 }
            let start = path.isEmpty ? CGPoint.zero : path.currentPoint
            let base = cmd == cmd.lowercased() ? start : .zero
            func point() -> CGPoint { CGPoint(x: base.x + read(),y: base.y + read()) }
            let previous = control
            control = nil
            switch cmd.uppercased() {
            case "M":
                path.move(to:point())
                cmd = cmd == "m" ? "l" : "L"
            case "L": path.addLine(to:point())
            case "H": path.addLine(to:CGPoint(x:base.x+read(),y:start.y))
            case "V": path.addLine(to:CGPoint(x:start.x,y:base.y+read()))
            case "Q":
                let mid = point()
                path.addQuadCurve(to:point(),control:mid)
            case "C","S":
                let p = previous ?? start
                let first = cmd.uppercased() == "S" ? CGPoint(x:2*start.x-p.x,y:2*start.y-p.y) : point()
                let second = point()
                path.addCurve(to:point(),control1:first,control2:second)
                control = second
            case "A":
                let rx = read(), ry = read(), angle = read() * .pi / 180
                let large = read() != 0, sweep = read() != 0
                arc(path, start, point(), rx, ry, angle, large, sweep)
            case "Z": path.closeSubpath(); cmd = "M"
            default: return path
            }
        }
        return path
    }

    // Transform the endpoint representation to a unit circle, then scale and rotate back.
    private static func arc(_ path: CGMutablePath, _ start: CGPoint, _ end: CGPoint,
                            _ rx: CGFloat, _ ry: CGFloat, _ angle: CGFloat, _ large: Bool, _ sweep: Bool) {
        guard rx > 0, ry > 0, start != end else { path.addLine(to:end); return }
        let c = cos(angle), s = sin(angle)
        let dx = (start.x-end.x)/2, dy = (start.y-end.y)/2
        let x = (c*dx+s*dy)/rx, y = (c*dy-s*dx)/ry
        let scale = max(1,hypot(x,y))
        let a = x/scale, b = y/scale
        let d = a*a+b*b
        let factor = (large == sweep ? -1.0 : 1.0) * sqrt(max(0,(1-d)/d))
        let cx = b*factor, cy = -a*factor
        let mx = (start.x+end.x)/2 + scale*(rx*c*cx - ry*s*cy)
        let my = (start.y+end.y)/2 + scale*(rx*s*cx + ry*c*cy)
        let t = CGAffineTransform(a:rx*c*scale,b:rx*s*scale,c:-ry*s*scale,d:ry*c*scale,tx:mx,ty:my)
        path.addArc(center:.zero,radius:1,startAngle:atan2(b-cy,a-cx),endAngle:atan2(-b-cy,-a-cx),
                    clockwise:!sweep,transform:t)
    }
}
