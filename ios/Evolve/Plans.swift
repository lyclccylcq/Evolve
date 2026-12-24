import SwiftUI

func shortTitle(_ name: String) -> String {
    let head = name.components(separatedBy: CharacterSet(charactersIn: "\r\n。；;|｜（(")).first ?? name
    let short = head.replacingOccurrences(of: #"^(星期|周)[一二三四五六日天]\s*[·:：-]\s*"#,
                                          with: "", options: .regularExpression)
        .replacingOccurrences(of: #"(力量训练|训练日|训练)?\s*[AB12]?$"#, with: "", options: .regularExpression).clean
    if short == "上肢" || short == "下肢" {
        let detail = name.components(separatedBy: CharacterSet(charactersIn: "（(")).dropFirst().first ?? ""
        let first = detail.components(separatedBy: CharacterSet(charactersIn: "）)+＋、/／,，")).first ?? ""
        if ["胸","背","肩","手臂","腿","臀"].contains(first) { return first == "手臂" ? first : first + "部" }
    }
    return short.isEmpty ? name : short
}

struct DayCell: View {
    let date: String
    let selected: Bool
    let plan: DayEntry?
    let fallback: String?
    var label: String {
        let actual = plan?.sessions?.first { $0.status == "active" } ?? plan?.sessions?.first { $0.status == "done" }
        if let name = actual?.title { return shortTitle(name) }
        if plan?.cancelled == true { return "取消" }
        let name = plan?.plan?.name ?? plan?.name ?? fallback ?? ""
        return name.isEmpty ? "—" : shortTitle(name)
    }
    var body: some View {
        NavigationLink { PlanView(scope: .date(date)) } label: {
            VStack(spacing: 6) {
                Text(String(Int(date.suffix(2)) ?? 1)).font(.headline)
                Text(String(label.prefix(2))).font(.caption).lineLimit(1).minimumScaleFactor(0.7)
                Image(systemName: plan?.trained == true ? "checkmark" : "circle.fill")
                    .font(.system(size: plan?.trained == true ? 10 : 5, weight: .bold)).frame(height: 10)
                    .opacity(plan?.trained == true || plan?.custom == true || plan?.plan != nil ? 1 : 0)
            }.padding(.vertical, 9).frame(maxWidth: .infinity)
                .background(selected ? Color.brand : .card, in: RoundedRectangle(cornerRadius: 14))
                .foregroundStyle(selected ? Color.rgb(0x201B17) : .ink)
        }.accessibilityLabel("\(date) \(label)" + (plan?.trained == true ? " 已完成" : ""))
    }
}
struct WeekStrip: View {
    let today: Today
    var body: some View {
        if let date = LocalDay.parse(today.date) {
            HStack(spacing: 4) {
                ForEach(0..<7, id: \.self) { i in
                    let day = LocalDay.calendar.date(byAdding: .day, value: i - LocalDay.mondayIndex(date), to: date) ?? date
                    let key = LocalDay.key(day)
                    VStack {
                        Text(LocalDay.week[i]).font(.caption).foregroundStyle(Color.muted)
                        DayCell(date: key, selected: key == today.date, plan: today.week.first { $0.date == key }, fallback: nil)
                    }
                }
            }
        }
    }
}
struct MonthView: View {
    let today: String
    @State private var offset = 0
    var first: Date {
        let anchor = LocalDay.parse(String(today.prefix(7)) + "-01") ?? Date()
        return LocalDay.calendar.date(byAdding: .month, value: offset, to: anchor) ?? anchor
    }
    var body: some View {
        VStack {
            HStack {
                Button { offset -= 1 } label: { Image(systemName: "chevron.left") }
                Spacer()
                Text(LocalDay.key(first, month: true)).font(.title2.bold())
                Spacer()
                Button { offset += 1 } label: { Image(systemName: "chevron.right") }
            }.padding()
            Remote(ProgramResponse.self, "program", query: ["month": LocalDay.key(first, month: true)]) { data in
                Page {
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 4), count: 7), spacing: 8) {
                        ForEach(LocalDay.week, id: \.self) { Text($0).hint() }
                        ForEach(0..<LocalDay.mondayIndex(first), id: \.self) { _ in Color.clear.frame(height: 1) }
                        ForEach(0..<(LocalDay.calendar.range(of: .day, in: .month, for: first)?.count ?? 0), id: \.self) { i in
                            cell(i, data)
                        }
                    }
                    Text("点日期查看训练安排　✓ 已完成　● 单独安排").hint()
                    Button("今天") { offset = 0 }.buttonStyle(ActionStyle(strong: false))
                }
            }
        }.screen("月历")
    }
    func cell(_ i: Int, _ data: ProgramResponse) -> some View {
        let day = LocalDay.calendar.date(byAdding: .day, value: i, to: first) ?? first
        let key = LocalDay.key(day)
        let index = LocalDay.mondayIndex(day)
        let template = data.week.indices.contains(index) ? data.week[index] : nil
        let info = data.month_activity?[key] ?? (data.month_activity == nil && template?.date == key ? template : nil)
        return DayCell(date: key, selected: key == today, plan: info, fallback: template?.name)
    }
}
struct WeekView: View {
    var body: some View {
        Remote(ProgramResponse.self, "program") { value in
            Page {
                if let program = value.program {
                    Text(program.name).font(.title.bold())
                    Text(program.description ?? "").hint()
                    Text("修改周计划").font(.headline)
                    Text("每周固定安排，已单独调整的日期保持不变。").hint()
                    ForEach(Array(value.week.prefix(7).enumerated()), id: \.offset) { i, day in
                        NavigationLink { PlanView(scope: .weekly(i)) } label: {
                            DetailRow("周" + LocalDay.week[i] + "  ·  " + (day.name ?? ""), day.focus ?? "").tile()
                        }
                    }
                } else {
                    Text("还没有周计划。可以先从周栏编辑单日，或与教练制定一周计划。")
                    NavigationLink("和教练制定计划") { CoachView(thread: "coach") }.buttonStyle(ActionStyle())
                }
            }
        }.screen("周计划")
    }
}
struct VersionsView: View {
    @Environment(Account.self) var account
    @State private var work = Work()
    var body: some View {
        Remote([Version].self, "program/history") { versions in
            Page {
                if versions.isEmpty { Text("还没有可撤销的修改。这里会保留最近 10 次变更。").hint() }
                ForEach(versions, id: \.revision) { item in
                    VStack(alignment: .leading, spacing: 10) {
                        Text(item.time).hint()
                        Text(item.label).font(.headline)
                        Text(item.details)
                        if versions.first?.revision == item.revision {
                            let message = (item.creates_week == true ? "将移除首次创建的周计划。" : "将恢复到修改前的计划。") + "已有训练记录会保留。\n" + item.details
                            ConfirmAction(title: "撤销这次修改", message: message) {
                                work.run {
                                    defer { account.refresh() }
                                    let result = try await account.api.fetch(Ack.self, "program/undo", method: "POST", body: ["revision":item.revision])
                                    work.notice = result.message ?? "已更新，请核对最新计划"
                                }
                            }
                        }
                    }.tile()
                }
            }
        }.screen("计划版本").handling(work)
    }
}

struct PlanView: View {
    struct Selection: Identifiable { let id: Int; let move: Move }
    let scope: PlanScope
    @Environment(Account.self) var account
    @Environment(\.dismiss) var dismiss
    @State private var detail: PlanDetail?
    @State private var draft = PlanDay()
    @State private var message = ""
    @State private var selected: Selection?
    @State private var work = Work()
    @State private var stale = false
    var body: some View {
        Page {
            if let detail {
                summary(detail)
                if detail.session_status == nil {
                    EntryField("名称", $draft.name)
                    Picker("安排", selection: $draft.type) {
                        Text("力量日").tag("strength")
                        Text("有氧日").tag("cardio")
                        Text("休息日").tag("rest")
                    }.pickerStyle(.segmented)
                    EntryField("训练重点", Binding(get: { draft.focus ?? "" }, set: { draft.focus = $0 }))
                } else {
                    Text("已有训练，以下显示开始时采用的目标。").hint()
                    Text(draft.name).font(.title2.bold())
                }
                ForEach(Array(draft.exercises.enumerated()), id: \.offset) { i, move in
                    moveRow(move, i, detail.session_status == nil)
                }
                if detail.session_status == nil { controls(detail) }
            } else if !work.busy { Button("重新加载") { reload() } }
        }.screen(scope.title).handling(work)
            .task { if detail == nil { reload() } }
            .sheet(item: $selected) { item in
                MoveEditor(move: item.move) { value in
                    if draft.exercises.indices.contains(item.id) { draft.exercises[item.id] = value }
                    else { draft.exercises.append(value) }
                    selected = nil
                }
            }
    }
    func reload() {
        work.run {
            let response = try await account.api.fetch(PlanDetail.self, scope.path)
            try scope.check(response)
            detail = response
            draft = response.day
            if draft.type == "unplanned" { draft.type = "strength" }
            stale = false
        }
    }
    @ViewBuilder func summary(_ detail: PlanDetail) -> some View {
        if case .date = scope {
            Text(detail.cancelled == true ? "已取消" : (detail.custom == true ? "仅此日期" : "单日计划 · 不改变周模板")).hint()
        } else { Text("每周固定安排 · 不影响已调整的单日").hint() }
        if let minutes = detail.estimated_minutes, minutes > 0 {
            Text("原计划约 \(minutes) 分钟 · 拉伸 \(detail.stretch_minutes ?? 0) 分钟").hint()
        }
        if let conflicts = detail.equipment_conflicts, !conflicts.isEmpty {
            Text("缺少器材 · " + conflicts.joined(separator: "、")).foregroundStyle(Color.action)
            if let value = detail.equipment_suggestion { Button("预览替代动作") { draft = value } }
        }
    }
    func moveRow(_ move: Move, _ i: Int, _ canEdit: Bool) -> some View {
        VStack(alignment: .leading, spacing: 9) {
            NavigationLink { GuideView(name: move.name) } label: {
                DetailRow("\(i+1)  " + move.name, move.kind.title + " · " + move.summary)
            }
            if let notes = move.notes, !notes.isEmpty { Text(notes).hint() }
            if canEdit {
                HStack(spacing: 22) {
                    Button("编辑") { selected = Selection(id: i, move: move) }
                    Button { draft.exercises.swapAt(i,i-1) } label: { Image(systemName: "arrow.up") }.disabled(i == 0)
                    Button { draft.exercises.swapAt(i,i+1) } label: { Image(systemName: "arrow.down") }.disabled(i+1 == draft.exercises.count)
                    Spacer()
                    Button("移除", role: .destructive) { draft.exercises.remove(at: i) }
                }
            }
        }.tile()
    }
    @ViewBuilder func controls(_ detail: PlanDetail) -> some View {
        if draft.type != "rest" {
            Button("添加动作") { selected = Selection(id: -1, move: Move()) }.buttonStyle(ActionStyle(strong: false))
                .disabled(draft.exercises.count >= 17)
        }
        if case .date = scope {
            EntryField("请教练调整这一天", $message)
            Button("生成建议草稿") {
                work.run {
                    draft = try await account.api.fetch(PlanDay.self, scope.path + "/suggestion", method: "POST",
                                                        body: ["revision":detail.revision,"message":message.clean])
                    work.notice = "已生成草稿，核对后点保存才会生效"
                }
            }.disabled(message.clean.isEmpty || stale)
        }
        if stale {
            Text("这份计划已失效。重新加载将替换当前草稿。").hint()
            Button("重新加载") { reload() }
        }
        Button("保存计划") {
            work.run {
                let change = PlanChange(revision: detail.revision, day: try draft.checked())
                do {
                    let response = try await account.api.fetch(PlanDetail.self, scope.path, method: "PUT", body: change)
                    try scope.check(response)
                    account.refresh()
                    dismiss()
                } catch let failure as ServerError { stale = failure.status == 409; throw failure }
            }
        }.buttonStyle(ActionStyle()).disabled(stale)
    }
}

struct MoveEditor: View {
    @State var move: Move
    let saved: (Move) -> Void
    @State private var weight = ""
    @State private var work = Work()
    var body: some View {
        Page {
            Text("编辑动作").font(.title2.bold())
            EntryField("动作名称", $move.name)
            Picker("动作类型", selection: $move.kind) {
                ForEach(Kind.allCases, id: \.self) { kind in Text(kind.title).tag(kind) }
            }
            if move.kind != .stretch {
                Stepper("组数  \(move.sets)", value: $move.sets, in: 1...20)
                EntryField("重量 kg · 自重填 0", $weight, numeric: true)
                Stepper("休息  \(move.rest_sec) 秒", value: $move.rest_sec, in: 0...600, step: 5)
            }
            EntryField(move.kind == .stretch ? "拉伸分钟数" : "次数或时长，例如 8–10 或 20分钟", $move.reps)
            EntryField("提示", Binding(get: { move.notes ?? "" }, set: { move.notes = $0 }))
            Button("完成") {
                work.run {
                    guard let n = weight.decimalValue else { throw Problem("请检查重量") }
                    move.weight = n
                    saved(try move.checked())
                }
            }.buttonStyle(ActionStyle())
        }.onAppear { weight = number(move.weight) }.handling(work)
    }
}
