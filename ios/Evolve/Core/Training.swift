import Foundation

extension String {
    var clean: String { trimmingCharacters(in: .whitespacesAndNewlines) }
    var decimalValue: Double? {
        guard let n = Double(clean.replacingOccurrences(of: ",", with: ".")), n.isFinite else { return nil }
        return n
    }
    var firstNumber: Int? {
        Int(drop(while: { !$0.isNumber }).prefix(while: \.isNumber))
    }
}

func number(_ value: Double) -> String {
    value.formatted(.number.locale(Locale(identifier: "en_US_POSIX")).grouping(.never).precision(.fractionLength(0...2)))
}

enum LocalDay {
    static var calendar: Calendar { Calendar(identifier: .gregorian) }
    static func key(_ date: Date, month: Bool = false) -> String {
        let parts = calendar.dateComponents([.year, .month, .day], from: date)
        let ym = String(format: "%04d-%02d", parts.year!, parts.month!)
        return month ? ym : ym + String(format: "-%02d", parts.day!)
    }
    static func parse(_ key: String) -> Date? {
        let digits = key.split(separator: "-").compactMap { Int($0) }
        guard digits.count == 3,
              let date = calendar.date(from: DateComponents(year: digits[0], month: digits[1], day: digits[2], hour: 12)),
              self.key(date) == key else { return nil }
        return date
    }
    static func mondayIndex(_ date: Date) -> Int { (calendar.component(.weekday, from: date) + 5) % 7 }
    static let week = ["一", "二", "三", "四", "五", "六", "日"]
}

struct Problem: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

enum Kind: String, Codable, CaseIterable {
    case warmup, strength, core, cardio, stretch
    var index: Int { Self.allCases.firstIndex(of: self)! }
    var title: String { ["热身", "力量训练", "核心", "有氧", "练后拉伸"][index] }
    var timed: Bool { self == .warmup || self == .cardio || self == .stretch }
}

struct SetLog: Decodable {
    let id: Int?
    let weight: Double
    let reps: Int
    let rpe: Double?
    func summary(unit: String) -> String {
        (weight > 0 ? "\(number(weight)) kg × " : "") + "\(reps) \(unit)" + (rpe.map { " · RPE \(number($0))" } ?? "")
    }
}

struct SetRequest: Encodable {
    let request_id: String
    let weight: Double
    let reps: Int
    let rpe: Double?
}

struct Exercise: Decodable, Identifiable {
    let id: Int
    let name: String
    let kind: Kind
    let target_sets: Int
    let target_reps: String
    let target_weight: Double
    let rest_sec: Int
    let notes: String?
    let target_source: String?
    let sets: [SetLog]

    var count: Int { kind.timed ? 1 : max(1, target_sets) }
    var complete: Bool { sets.count >= count }
    var unit: String {
        if kind.timed { return "分钟" }
        return target_reps.contains("秒") || target_reps.lowercased().hasSuffix("s") ? "秒" : "次"
    }
    var target: String {
        let value = target_reps.trimmingCharacters(in: CharacterSet(charactersIn: "分钟秒sS次 "))
        return (target_weight > 0 ? "\(number(target_weight)) kg × " : "") + "\(value) \(unit)"
    }
    var prompt: String { "第 \(sets.count + 1) / \(count) 组 · \(target)" }
}

struct Workout: Decodable, Identifiable {
    let id: Int
    let date: String
    let title: String
    let status: String
    let notes: String?
    let calories: Double?
    let minutes: Int?
    let stretch_minutes: Int?
    let planned_stretch_minutes: Int?
    let report_status: String?
    let exercises: [Exercise]
    var active: Bool { status == "active" }
    var ordered: [Exercise] { exercises.sorted { $0.kind.index < $1.kind.index } }
    var done: Int { exercises.filter(\.complete).count }
    var allDone: Bool { done == exercises.count && done > 0 }
    var volume: Double {
        exercises.filter { $0.kind != .stretch }.flatMap(\.sets).reduce(0) { $0 + $1.weight * Double($1.reps) }
    }
    func focus(_ id: Int?, afterLogging: Bool = false) -> Exercise? {
        let current = exercises.first { $0.id == id }
        if let current, !afterLogging || !current.complete { return current }
        return ordered.first { !$0.complete } ?? current ?? ordered.last
    }
    func next(after id: Int) -> Exercise? {
        let moves = ordered
        return moves.drop(while: { $0.id != id }).dropFirst().first { !$0.complete }
            ?? moves.first { $0.id != id && !$0.complete }
    }
}

struct DayEntry: Decodable {
    struct Brief: Decodable { let status: String; let title: String? }
    struct Preview: Decodable { let name: String; let type: String }
    let name, date, type, focus: String?
    let cancelled, custom, is_today: Bool?
    let plan: Preview?
    let sessions: [Brief]?
    var trained: Bool { sessions?.contains { $0.status == "done" } == true }
}

struct Today: Decodable {
    let date: String
    var session: Workout?
    let plan_day: DayEntry?
    let week: [DayEntry]
    let plan_conflicts, equipment_conflicts: [String]?
    let plan_revision, goal_reminder, cancel_reason: String?
    let has_program: Bool
    var active: Bool { session?.active == true }
    var completed: Bool { (!active && session?.date == date) || plan_day?.trained == true }
    var startTitle: String? {
        guard !active else { return nil }
        guard let plan_day else { return "找教练制定计划" }
        if completed { return "加练有氧和核心" }
        if plan_day.cancelled == true { return "恢复并开始训练" }
        if plan_day.type == "rest" { return "加练轻松有氧" }
        return plan_day.type == "cardio" ? "开始有氧" : "开始训练"
    }
}

struct Move: Codable, Equatable {
    var name = ""
    var kind = Kind.strength
    var sets = 3
    var reps = "8-12"
    var weight: Double = 0
    var rest_sec = 90
    var notes: String? = ""
    var summary: String {
        if kind == .stretch { return reps }
        return "\(sets) 组 × \(reps)" + (weight > 0 ? " · \(number(weight)) kg" : "")
            + (rest_sec > 0 ? " · 休息 \(rest_sec) 秒" : "")
    }
    func checked() throws -> Move {
        var value = self
        value.name = name.clean
        value.reps = reps.clean
        value.notes = notes?.clean ?? ""
        guard !value.name.isEmpty, !value.reps.isEmpty else { throw Problem("请填写动作名称和次数或时长") }
        if kind == .stretch {
            let text = value.reps.hasSuffix("分钟") ? String(value.reps.dropLast(2)).clean : value.reps
            guard let minutes = Int(text), (1...120).contains(minutes) else { throw Problem("拉伸时长填 1 到 120 分钟") }
            value.reps = "\(minutes)分钟"
            value.sets = 1
            value.weight = 0
            value.rest_sec = 0
        }
        guard (1...20).contains(value.sets), (0...1000).contains(value.weight), (0...600).contains(value.rest_sec)
        else { throw Problem("请检查组数、重量和休息时间") }
        return value
    }
}

struct PlanDay: Codable, Equatable {
    var name = ""
    var type = "strength"
    var focus: String? = ""
    var exercises: [Move] = []
    func checked() throws -> PlanDay {
        var day = self
        day.name = name.clean
        day.focus = focus?.clean ?? ""
        guard !day.name.isEmpty else { throw Problem("请填写计划名称") }
        guard (type == "rest") == exercises.isEmpty else { throw Problem("休息日不能安排动作，训练日至少需要一个动作") }
        guard exercises.count <= 17, exercises.filter({ $0.kind != .stretch }).count <= 14 else {
            throw Problem("最多 14 个常规动作，含拉伸最多 17 个动作")
        }
        if type == "cardio" && exercises.contains(where: { $0.kind == .strength }) {
            throw Problem("有氧日不能包含力量动作")
        }
        day.exercises = try exercises.map { try $0.checked() }.sorted { $0.kind != .stretch && $1.kind == .stretch }
        return day
    }
}

struct PlanDetail: Decodable {
    let date, session_status: String?
    let index: Int?
    let revision: String
    let day: PlanDay
    let custom, cancelled: Bool?
    let stretch_minutes, estimated_minutes: Int?
    let equipment_conflicts: [String]?
    let equipment_suggestion: PlanDay?
}

enum PlanScope: Hashable {
    case date(String), weekly(Int)
    var path: String {
        switch self {
        case .date(let day): return "days/\(day)/plan"
        case .weekly(let day): return "program/days/\(day)"
        }
    }
    var title: String {
        switch self {
        case .date(let day): return day
        case .weekly(let day): return "每周" + LocalDay.week[day]
        }
    }
    func check(_ detail: PlanDetail) throws {
        guard !detail.revision.isEmpty else { throw Problem("缺少计划版本，请刷新") }
        switch self {
        case .date(let day) where detail.date == day && detail.index == nil: return
        case .weekly(let day) where detail.index == day && detail.date == nil: return
        default: throw Problem("计划范围不一致，请重新加载")
        }
    }
}

struct PlanChange: Encodable {
    let revision: String
    let day: PlanDay
}
struct ProgramResponse: Decodable {
    struct Program: Decodable { let name: String; let description: String? }
    let program: Program?
    let week: [DayEntry]
    let month_activity: [String: DayEntry]?
}
struct Version: Decodable {
    let revision, label, time, details: String
    let creates_week: Bool?
}
struct FinishRequest: Encodable { let notes: String; let stretch_minutes: Int? }

struct Countdown: Codable {
    var deadline: Date
    var total: Int
    let session: Int
    let label: String
    let detail: String
    var watch: Stopwatch?
    var timing: Bool { watch != nil }
    func remaining(at now: Date) -> Int { max(0, Int(ceil(deadline.timeIntervalSince(now)))) }
    mutating func extend() {
        deadline.addTimeInterval(30)
        total += 30
    }
    static func clock(_ seconds: Int) -> String { String(format: "%02d:%02d", seconds / 60, seconds % 60) }
}

struct Stopwatch: Codable {
    let exercise: Int
    let weight: Double
    let minutes: Bool
    let requestID: UUID
    var start: Date?
    var accumulated: TimeInterval = 0
    var submitted = false
    var alerted = false

    func elapsed(_ now: Date) -> TimeInterval {
        accumulated + (start.map { max(0,now.timeIntervalSince($0)) } ?? 0)
    }
    mutating func toggle(at now: Date) {
        if submitted { return }
        if start == nil { start = now }
        else { accumulated = elapsed(now); start = nil }
    }
    mutating func finish(at now: Date) -> SetRequest {
        if start != nil { toggle(at:now) }
        submitted = true
        let count = max(1,Int(minutes ? (accumulated/60).rounded() : accumulated.rounded(.down)))
        return SetRequest(request_id:requestID.uuidString,weight:weight,reps:count,rpe:nil)
    }
}
