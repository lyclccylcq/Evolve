import Foundation

struct Meal: Decodable, Identifiable {
    let id: Int
    let meal, date, description: String
    let calories, protein_g, carbs_g, fat_g: Double
    var macros: String { "蛋白质 \(number(protein_g)) · 碳水 \(number(carbs_g)) · 脂肪 \(number(fat_g)) g" }
}
struct Nutrition: Decodable {
    struct Planned: Decodable { let name, time, foods: String?; let calories: Double? }
    let calories, protein_g, carbs_g, fat_g: Double?
    let meals: [Planned]?
    let notes: String?
}
struct Diet: Decodable {
    let date: String
    let plan: Nutrition?
    let totals: Nutrition
    let meals: [Meal]
}
struct MealRequest: Encodable {
    let request_id, date, meal, description: String
    let calories, protein_g, carbs_g, fat_g: Double
    init(key: String, date: String, meal: String, description: String, values: [Double]) throws {
        guard LocalDay.parse(date) != nil, !meal.clean.isEmpty, !description.clean.isEmpty,
              values.count == 4, values.allSatisfy({ (0...100000).contains($0) }) else {
            throw Problem("请检查日期、餐次、描述和营养数值")
        }
        request_id = key
        self.date = date
        self.meal = meal
        self.description = description.clean
        (calories, protein_g, carbs_g, fat_g) = (values[0], values[1], values[2], values[3])
    }
}
struct Food: Decodable {
    var name = ""
    var grams = 100.0
    var calories_per_100g = 0.0
    var protein_per_100g = 0.0
    var carbs_per_100g = 0.0
    var fat_per_100g = 0.0
    var nutrients: [Double] { [calories_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g] }
    var valid: Bool {
        !name.clean.isEmpty && name.count <= 100 && (0.1...5000).contains(grams)
            && (0...1000).contains(calories_per_100g) && nutrients.dropFirst().allSatisfy { (0...100).contains($0) }
    }
    static func totals(_ foods: [Food]) throws -> [Double] {
        guard (1...12).contains(foods.count), foods.allSatisfy(\.valid) else {
            throw Problem("请核对 1 到 12 种食物的名称、克数和每 100 g 营养数值")
        }
        func decimal(_ n: Double) -> Decimal { Decimal(string: String(n), locale: Locale(identifier: "en_US_POSIX")) ?? Decimal(n) }
        return (0..<4).map { index in
            var total = foods.reduce(Decimal.zero) { $0 + decimal($1.grams) * decimal($1.nutrients[index]) / 100 }
            var rounded = Decimal.zero
            NSDecimalRound(&rounded, &total, 1, .plain)
            return NSDecimalNumber(decimal: rounded).doubleValue
        }
    }
}
struct Estimate: Decodable { let foods: [Food]; let notes: String?; let estimated: Bool }

struct Message: Decodable, Identifiable {
    let id: Int
    let role, content: String
}
struct Receipt: Decodable {
    let tool, summary, detail, status, reason_code, suggestion: String?
    let changed, uncertain: Bool?
}
struct Reply: Decodable {
    let reply, execution_status, diagnosis: String?
    let changed: Bool?
    let actions: [Receipt]?
}
struct CoachTask: Decodable, Identifiable {
    let request_id, thread, message, state: String
    let stage, detail, code: String?
    let photo: Bool
    let position, attempt, elapsed_ms: Int
    let result: Reply?
    var id: String { request_id }
    var pending: Bool { ["running", "queued", "paused"].contains(state) }
    var canRetry: Bool {
        state == "failed" && !photo && result?.changed != true
            && result?.actions?.contains(where: { $0.uncertain == true || $0.changed == true }) != true
    }
    var title: String {
        switch state {
        case "running":
            let stages = ["prepare":"正在准备", "model":"正在等待教练回复", "answer":"教练正在回复",
                          "lookup":"正在查阅记录", "recheck":"正在复核", "photo":"正在识别照片",
                          "validate":"正在检查计划", "repair":"正在修正计划", "validate_repair":"正在复查修改",
                          "execute":"正在执行", "history":"正在保存对话"]
            return (stages[stage ?? ""] ?? "正在执行") + (attempt > 0 ? " · 第 \(attempt) 次" : "")
        case "queued": return position > 0 ? "排队中 · 第 \(position) 位" : "等待执行"
        case "paused": return "需要你确认"
        case "done": return "已完成"
        case "cancelled": return "已取消"
        case "partial": return "部分完成 · 请核对"
        case "interrupted": return "结果待核对"
        default: return "未完成"
        }
    }
}
struct AIStatus: Decodable {
    let configured, available, api_key_saved: Bool
    let vision: Bool?
    let base_url, model, message: String?
    let `protocol`: String?
}
struct AIRequest: Encodable {
    let base_url, model: String
    let `protocol`: String
    let vision: Bool
    let api_key: String?
    init(address: String, model: String, kind: String, vision: Bool, key: String, saved: AIStatus?) throws {
        let url = try Credentials.endpoint(address, ai: true)
        guard (1...150).contains(model.clean.count) else { throw Problem("请填写模型名称") }
        if key.clean.isEmpty {
            guard saved?.api_key_saved == true, let prior = saved?.base_url,
                  (try? Credentials.endpoint(prior, ai: true)) == url else {
                throw Problem("首次配置或更换地址，请填写对应服务的 Key")
            }
        }
        guard key.count <= 2048, !key.clean.contains(where: \.isWhitespace) else { throw Problem("请检查 Key 格式") }
        self.base_url = url.absoluteString
        self.model = model.clean
        self.protocol = kind
        self.vision = vision
        self.api_key = key.clean.isEmpty ? nil : key.clean
    }
}
struct Review: Decodable {
    let id: Int
    let status, decision, summary, attention, error, reason: String?
    let changes: [String]
    let can_apply, can_undo, is_current: Bool
    var pending: Bool { status == "running" || status == "queued" }
}
struct ReviewState: Decodable {
    let enabled, auto_apply: Bool
    let latest: Review?
    let conflicts: [String]
    let next_review_date: String?
}
struct Report: Decodable {
    let session_id: Int
    let status: String
    let content, date, title, details: String?
    let coach_job_id: Int?
    let review: Review?
}
struct Guide: Decodable {
    let name, source_name, image_note, muscles, setup, breathing: String?
    let images, steps, key_points, mistakes: [String]?
}

struct Honor: Decodable, Identifiable {
    let id, name: String
    let days, kg: Int?
    let condition: String?
    let available: Bool?
}
struct Series: Decodable, Identifiable {
    let id, name: String
    let metric, goal, rule: String?
    let titles: [Honor]
}
struct Goal: Decodable {
    let mode, state, summary, progress, deadline, note, last_weight, next_update, reminder: String?
    let has_program, review_enabled, update_due: Bool?
}
struct Personal: Decodable {
    let name, avatar_id, title_id, today: String
    let active_title_id, equipped_title_id: String?
    let title_series: [Series]
    let goal_plan: Goal?
    let auto_weight: Bool
    let total_weight_kg: Double
    let today_index, total_days, streak: Int
    let week: [Bool]
    let titles, weight_titles: [Honor]
    var checked: Bool { week.indices.contains(today_index) && week[today_index] }
    var activeID: String { active_title_id ?? equipped_title_id ?? title_id }
    var active: String {
        (titles + weight_titles + title_series.flatMap(\.titles)).first { $0.id == activeID }?.name ?? ""
    }
    func unlocked(_ item: Honor) -> Bool {
        if let eligible = item.available { return eligible }
        if let kg = item.kg { return total_weight_kg >= Double(kg) }
        return (item.days ?? Int.max) <= total_days
    }
}
struct Strength: Decodable {
    struct Target: Decodable { let weight: Double; let rule_text: String? }
    let exercise: String
    let weight: Double
    let reps: Int
    let source, date, note, last_session_date: String?
    let estimated_1rm, best_1rm, prev_weight: Double?
    let prev_reps: Int?
    let last_sets: [SetLog]?
    let next_target: Target?
}
struct StrengthRequest: Encodable { let exercise: String; let weight: Double; let reps: Int }
struct Equipment: Decodable {
    struct Item: Decodable, Identifiable { let id, name: String }
    struct Category: Decodable { let name: String; let items: [Item] }
    struct Preset: Decodable { let name: String; let ids: [String] }
    let categories: [Category]
    let presets: [Preset]
    let selected: [String]
}

struct Counts: Decodable {
    let label: String?
    let sessions, sets, minutes: Int
    let calories, volume: Double
}
struct Muscle: Decodable { let name: String; let sets, weekly_sets, volume: Double }
struct TrainingStats: Decodable {
    let title, subtitle: String
    let body: String?
    let current_index: Int?
    let totals: Counts
    let buckets: [Counts]
    let muscles: [Muscle]
    let sessions: [Workout]
}
struct ActivitySummary: Decodable {
    struct Day: Decodable {
        let date: String
        let sessions, minutes, sets, level: Int
        let volume: Double
        let session_ids: [Int]
    }
    let start, end: String
    let days: [Day]
    let trained_days, streak_weeks: Int
}
struct Intake: Decodable {
    let label: String?
    let days: Int
    let elapsed_days: Int?
    let calories, protein_g, carbs_g, fat_g, burned: Double
    let gap: Double?
}
struct DietStats: Decodable {
    struct Base: Decodable { let value, daily, activity_factor: Double?; let method: String?; let missing: [String]? }
    struct Day: Decodable { let date: String; let meals: Int; let calories, burned: Double; let gap: Double? }
    let title, subtitle: String
    let bmr: Base
    let plan: Nutrition?
    let totals: Intake
    let current_index: Int?
    let buckets: [Intake]
    let days: [Day]
    let meals: [Meal]
}
struct Ranking: Decodable {
    struct Entry: Decodable {
        let rank, sets, sessions: Int
        let name: String
        let avatar_id, title_id, title: String?
        let volume: Double
        let is_me: Bool
    }
    let title, subtitle, timezone: String
    let previous_rank, my_rank: Int?
    let entries: [Entry]
    var trained: [Entry] { entries.filter { $0.sets > 0 } }
    var podium: [Entry] {
        let winners = trained.filter { $0.rank <= 3 && $0.volume > 0 }
        return Set(winners.map(\.rank)).count == winners.count ? winners : []
    }
}
