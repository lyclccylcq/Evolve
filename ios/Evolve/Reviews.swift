import SwiftUI

struct Reports: View {
    var body: some View {
        Remote([Report].self, "reports", query:["limit":"50"]) { list in
            Page {
                if list.isEmpty { Text("还没有训练报告").hint() }
                ForEach(list, id: \.session_id) { item in
                    NavigationLink { ReportView(id: item.session_id) } label: {
                        DetailRow(item.title ?? "训练报告", item.date ?? "").tile()
                    }
                }
            }
        }.screen("训练报告")
    }
}
struct ReportView: View {
    let id: Int
    @Environment(Account.self) var account
    @State private var report: Report?
    @State private var work = Work()
    @State private var trigger = UUID()
    @State private var generation = UUID()
    var path: String { "sessions/\(id)/report" }
    var body: some View {
        Page {
            if let report {
                if report.status == "pending" {
                    ProgressView("教练正在分析这次训练…")
                } else {
                    if report.status == "outdated" { Text("训练记录已经变化，以下为旧报告。").hint() }
                    if report.status == "failed" { Text("报告未生成，以下为训练简报。").hint() }
                    if let content = report.content, !content.isEmpty { MarkdownText(content).tile() }
                    if let details = report.details, !details.isEmpty {
                        DisclosureGroup("查看详情") { MarkdownText(details).padding(.vertical) }
                    }
                    if let review = report.review {
                        NavigationLink { ReviewView(job: review.id) } label: {
                            DetailRow(review.can_apply ? "有调整建议 · 去看看" : "看计划建议", review.summary ?? "").tile()
                        }
                    }
                    NavigationLink("继续问教练") { CoachView(thread: "session-\(id)") }.buttonStyle(ActionStyle())
                    ConfirmAction(title: report.status == "none" ? "生成报告" : "重新生成报告",
                                  message: "会使用你的 AI 配置，可能产生费用。", destructive: false) {
                        work.run {
                            self.report = try await account.api.fetch(Report.self, path, method:"POST",
                                                                      query:["force":String(report.status != "none")])
                            trigger = UUID()
                        }
                    }
                }
            } else { ProgressView() }
            Button("刷新") { trigger = UUID() }
        }.screen("教练点评").handling(work)
            .task(id: trigger) {
                do {
                    repeat {
                        let result = try await account.api.fetch(Report.self, path)
                        report = result
                        guard result.status == "pending" else { return }
                        try await Task.sleep(for: .seconds(3))
                    } while !Task.isCancelled
                } catch is CancellationError {} catch { work.notice = error.localizedDescription }
            }
    }
}

struct ReviewView: View {
    var job: Int? = nil
    @Environment(Account.self) var account
    @State private var state: ReviewState?
    @State private var work = Work()
    @State private var trigger = UUID()
    @State private var selected: Int?
    @State private var polling: UUID?
    let root = "coach/review"
    var body: some View {
        Page {
            if let state {
                Toggle("开启计划复核", isOn: Binding(get: { state.enabled }, set: { save($0, state.auto_apply) }))
                Toggle("自动应用适合的调整", isOn: Binding(get: { state.auto_apply }, set: { save(state.enabled,$0) }))
                    .disabled(!state.enabled)
                Text("关闭自动应用后，先查看建议，再决定是否调整。复核会使用你配置的 AI 服务。").hint()
                if let date = state.next_review_date { Text("下次复核  " + date).hint() }
                if !state.conflicts.isEmpty { Text(state.conflicts.joined(separator: "\n")).foregroundStyle(Color.action) }
                if let review = state.latest { card(review) }
                else { Text("还没有复评结果。完成训练后可查看简报和复核建议。").hint() }
                Button("重新评估") { action(root) }.buttonStyle(ActionStyle()).disabled(state.latest?.pending == true)
            } else { ProgressView() }
            Button("刷新") { trigger = UUID() }
        }.screen("计划复核与自动适配").handling(work)
            .onAppear { if state == nil { selected = job } }
            .task(id: trigger) {
                let token = UUID()
                polling = token
                do {
                    repeat {
                        let path = root + (selected.map { "/\($0)" } ?? "")
                        let result = try await account.api.fetch(ReviewState.self, path)
                        guard polling == token else { return }
                        state = result
                        if result.latest?.status == "superseded", selected != nil { selected = nil; continue }
                        guard result.latest?.pending == true else { return }
                        try await Task.sleep(for: .seconds(3))
                    } while !Task.isCancelled
                } catch is CancellationError {} catch { work.notice = error.localizedDescription }
            }
    }
    func card(_ review: Review) -> some View {
        let path = "\(root)/\(review.id)/"
        let statuses = ["queued":"等待复评","running":"教练正在复核计划","failed":"复评未完成","superseded":"数据已变化"]
        let decisions = ["adjusted":"已调整下次安排","confirmation_required":review.is_current ? "有调整建议，待确认" : "建议已过期",
                         "insufficient":"信息不足，暂时保持","undone":"已撤销本次调整","discarded":"已忽略本次建议"]
        return VStack(alignment: .leading, spacing: 12) {
            Text(statuses[review.status ?? ""] ?? decisions[review.decision ?? ""] ?? "保持当前计划").font(.headline)
            Text([review.summary,review.reason,review.attention,review.error].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator:"\n")).hint()
            ForEach(Array(review.changes.enumerated()), id: \.offset) { _, change in Text(change) }
            if review.can_apply {
                ConfirmAction(title: "应用调整", message: review.changes.joined(separator: "\n"), destructive: false) { action(path+"apply") }
                ConfirmAction(title: "忽略建议", message: "保留当前安排。") { action(path+"discard") }
            }
            if review.can_undo { ConfirmAction(title: "撤销调整", message: "保留已有训练记录。") { action(path+"undo") } }
        }.tile()
    }
    func action(_ path: String) { update(path, nil) }
    func save(_ enabled: Bool, _ auto: Bool) { update(root+"/settings",["enabled":enabled,"auto_apply":enabled && auto]) }
    func update(_ path: String, _ settings: [String:Bool]?) {
        work.run {
            polling = nil
            defer { trigger = UUID() }
            let result = try await account.api.fetch(ReviewState.self, path, method:settings == nil ? "POST" : "PUT", body:settings)
            state = result
            selected = result.latest?.id
            account.refresh()
        }
    }
}

struct GuideView: View {
    let name: String
    @Environment(Account.self) var account
    @State private var guide: Guide?
    @State private var work = Work()
    var body: some View {
        Page {
            if let timer = account.timer.countdown {
                HStack {
                    if let watch = timer.watch {
                        Text(watch.start == nil ? "已暂停" : "已用时间")
                        Spacer()
                        TimelineView(.periodic(from: .now, by: 1)) { tick in
                            Text(Countdown.clock(Int(watch.elapsed(tick.date)))).monospacedDigit()
                        }
                    } else {
                        Text("剩余时间")
                        Spacer()
                        Text(timer.deadline, style: .timer).monospacedDigit()
                    }
                }.tile()
            }
            Text(name).font(.title.bold())
            if let guide {
                Text(guide.source_name ?? "动作指导").hint()
                ForEach(guide.images ?? [], id: \.self) { path in ExerciseImage(path: path) }
                Text(guide.image_note ?? "").hint()
                part("主要肌群",guide.muscles)
                part("准备姿势",guide.setup)
                part("动作步骤",guide.steps?.enumerated().map { "\($0.offset+1). \($0.element)" }.joined(separator:"\n"))
                part("关键点",guide.key_points?.joined(separator:"\n"))
                part("常见错误",guide.mistakes?.joined(separator:"\n"))
                part("呼吸",guide.breathing)
                Button("重新生成讲解") { load(true) }
            } else if !work.busy { Button("重新加载") { load(false) } }
        }.screen("动作指导").handling(work).task { if guide == nil { load(false) } }
    }
    @ViewBuilder func part(_ title: String, _ text: String?) -> some View {
        if let text, !text.isEmpty { Text(title).font(.headline); Text(text).lineSpacing(5) }
    }
    func load(_ refresh: Bool) {
        work.run {
            guide = try await account.api.fetch(Guide.self,"exercise-guide",query:["name":name,"refresh":String(refresh)])
        }
    }
}
struct ExerciseImage: View {
    let path: String
    @Environment(Account.self) var account
    @State private var bytes: Data?
    @State private var failed = false
    var body: some View {
        Group {
            #if os(iOS)
            if let bytes, let image = UIImage(data: bytes) {
                Image(uiImage:image).resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius:16))
            } else if failed { Text("示意图暂时不可用").hint() }
            else { ProgressView() }
            #else
            EmptyView()
            #endif
        }.task(id:path) {
            guard path.split(separator:"/").count == 2 else { failed = true; return }
            do { bytes = try await account.api.bytes("exercise-images/" + path) }
            catch { failed = true }
        }
    }
}
