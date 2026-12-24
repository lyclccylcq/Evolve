import SwiftUI

struct Artwork: Decodable {
    struct Segment: Decodable {
        let data: String
        let stroke: Bool
        let section: String?
        let focus: [String]?
        let opacity: Double?
    }
    let gear: [String:[Segment]]
    let layers: [Segment]
    let badges: [String:[String]]
    static let shared = load("Artwork", Self.self)
    static func load<T: Decodable>(_ resource: String, _ type: T.Type) -> T? {
        guard let url = Bundle.main.url(forResource:resource,withExtension:"json"),
              let bytes = try? Data(contentsOf:url) else { return nil }
        return try? JSONDecoder().decode(type,from:bytes)
    }
}
struct GearArt: View {
    let id: String
    static let paths = Artwork.shared?.gear.mapValues { parts in
        parts.map { (Path(VectorPath.make($0.data)), $0.stroke) }
    }
    var body: some View {
        Canvas { context,size in
            context.scaleBy(x:size.width/48,y:size.height/48)
            for (path,stroke) in Self.paths?[id] ?? [] {
                if stroke { context.stroke(path,with:.foreground,style:StrokeStyle(lineWidth:2.4,lineCap:.round,lineJoin:.round)) }
                else { context.fill(path,with:.foreground) }
            }
        }.frame(width:45,height:45)
    }
}
struct FocusArt: View {
    let title: String
    static let paths = Artwork.shared?.layers.map { (Path(VectorPath.make($0.data)), $0) }
    var focus: String? {
        ["胸":"chest","胸部":"chest","胸肌":"chest","背":"back","背肌":"back","背部":"back",
         "肩":"shoulders","肩部":"shoulders","三角肌":"shoulders","手臂":"arms","臂部":"arms","臂":"arms",
         "腹":"core","腹部":"core","腹肌":"core","核心":"core","上肢":"upper","腿":"legs","腿部":"legs",
         "臀":"glutes","臀部":"glutes","臀肌":"glutes","下肢":"lower"][title]
    }
    var body: some View {
        if let focus {
            let lower = ["glutes","legs","lower"].contains(focus)
            let sections = lower ? ["lower",focus == "glutes" ? "glutes" : "legs"] : ["upper",focus == "back" ? "back" : "front"]
            Canvas { context,size in
                context.scaleBy(x:size.width/196,y:size.height/168)
                for _ in 0..<2 {
                    for (path,layer) in Self.paths ?? [] where sections.contains(layer.section ?? "") {
                        let selected = (layer.focus ?? []).contains { $0 == "true" || $0 == focus || ($0 == "!glutes" && focus != "glutes") }
                        context.opacity = layer.stroke || selected ? (layer.opacity ?? 0)/255 : 36/255
                        if layer.stroke { context.stroke(path,with:.color(.ink),lineWidth:1) }
                        else { context.fill(path,with:.color(selected ? .brand : .ink)) }
                    }
                    context.translateBy(x:196,y:0)
                    context.scaleBy(x:-1,y:1)
                }
            }.frame(width:126,height:108).accessibilityHidden(true)
        }
    }
}

struct BodyMap: View {
    let bodyType: String
    let muscles: [Muscle]
    let weeklyAverage: Bool
    let day: Bool
    struct Figure: Decodable {
        let vb: [CGFloat]
        let parts: [String:[String]]
    }
    static let labels = ["chest":"胸","upper-back":"背","lower-back":"背","trapezius":"背","rotator-cuff":"背",
                         "deltoids":"肩","biceps":"二头","triceps":"三头","quadriceps":"股四头","adductors":"股四头",
                         "hamstring":"腿后侧","gluteal":"臀","calves":"小腿","abs":"核心","obliques":"核心"]
    static let figures = Artwork.load("body_paths",[String:[String:Figure]].self)?.mapValues { sides in
        sides.mapValues { figure in
            (figure.vb,figure.parts.mapValues { paths in paths.map { Path(VectorPath.make($0)) } })
        }
    }
    func color(_ key: String) -> Color {
        let inert = ["head","hair","neck","hands","feet","knees","ankles"].contains(key)
        if inert { return .pair(0xEAEBE7,0x313634) }
        let muscle = muscles.first { $0.name == Self.labels[key] }
        let n = (weeklyAverage ? muscle?.weekly_sets : muscle?.sets) ?? 0
        let levels: [Double] = day ? [3,6,10] : [5,10,15]
        return n > 0 ? Color.greens[1+levels.filter { n >= $0 }.count] : .pair(0xDADFD9,0x424A45)
    }
    var body: some View {
        HStack(spacing:12) {
            ForEach(["front","back"],id:\.self) { key in
                Canvas { context,size in
                    guard let (box,parts) = Self.figures?[bodyType]?[key], box.count == 4 else { return }
                    let scale = min(size.width/box[2],size.height/box[3])
                    context.translateBy(x:(size.width-box[2]*scale)/2,y:(size.height-box[3]*scale)/2)
                    context.scaleBy(x:scale,y:scale)
                    context.translateBy(x:-box[0],y:-box[1])
                    for part in parts.keys.sorted() {
                        for path in parts[part] ?? [] {
                            context.fill(path,with:.color(color(part)))
                            context.stroke(path,with:.color(.card),lineWidth:2.5)
                        }
                    }
                }
            }
        }.frame(height:260).accessibilityHidden(true)
    }
}
