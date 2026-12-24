import SwiftUI

struct TrainingView: View {
    @Environment(Account.self) var account
    @State private var work = Work()
    @State private var conflict = false
    @State private var report: Int?
    @State private var focus: Int?
    @State private var finishing: Workout?
    @State private var allDone = false
    @State private var promptedSession: Int?
    var body: some View {
        Remote(Today.self, "today") { today in
            Page {
                HStack {
                    Text(today.date + (today.active ? "  ·  训练中" : "  ·  训练")).hint()
                    Spacer()
                    NavigationLink { MonthView(today: today.date) } label: { Label("月历", systemImage: "calendar") }
                }
                if let session = today.session, session.active {
                    active(session)
                } else {
                    overview(today)
                }
                if !today.active, let reminder = today.goal_reminder, !reminder.isEmpty {
                    NavigationLink { GoalView() } label: { DetailRow(reminder, icon: "scale").tile(.soft) }
                }
            }
            .onChange(of: today.active ? today.session?.id : nil, initial: true) { _, _ in
                if let timer = account.timer.countdown, !today.active || today.session?.id != timer.session {
                    account.timer.stop()
                }
            }
            .onChange(of: today.session?.allDone, initial: true) { _, complete in
                if complete == true, let session = today.session, session.active, session.id != promptedSession {
                    promptedSession = session.id
                    allDone = true
                }
            }
        }
        .handling(work)
        .onChange(of: account.timer.completedExercise) { _, id in
            if let id { focus = id; account.timer.completedExercise = nil }
        }
        .sheet(item: $finishing) { session in
            FinishView(session: session) { id in
                finishing = nil
                account.timer.stop()
                account.refresh()
                report = id
            }
        }
        .navigationDestination(isPresented: Binding(get: { report != nil }, set: { if !$0 { report = nil } })) {
            if let report { ReportView(id: report) }
        }
    }
    @ViewBuilder func overview(_ today: Today) -> some View {
        let plan = today.plan_day
        let name = today.completed ? today.session?.title ?? plan?.name : plan?.name
        HStack {
            VStack(alignment: .leading, spacing: 12) {
                Text(today.completed ? "今日已完成" : (plan?.cancelled == true ? "今日已取消" : "今日安排"))
                    .font(.caption.bold()).foregroundStyle(Color.action)
                Text(shortTitle(name ?? "暂无训练计划")).font(.largeTitle.bold())
                if let focus = plan?.focus, !focus.isEmpty { Text(focus).hint() }
                NavigationLink("今日安排  ›") { PlanView(scope: .date(today.date)) }
            }
            Spacer()
            if let name { FocusArt(title: shortTitle(name)) }
        }
        if let why = today.cancel_reason, !why.isEmpty { Text(why).hint() }
        if !today.completed, let missing = today.equipment_conflicts, !missing.isEmpty {
            NavigationLink { PlanView(scope: .date(today.date)) } label: {
                DetailRow("今天缺器材 · 换动作", missing.joined(separator: "、")).tile(.soft)
            }
        } else if let conflicts = today.plan_conflicts, !conflicts.isEmpty {
            NavigationLink { ReviewView() } label: { DetailRow("周计划缺器材 · 查看建议", conflicts.joined(separator: "、")).tile(.soft) }
        }
        HStack {
            NavigationLink { WeekView() } label: { Label("周计划", systemImage: "list.bullet") }
            Spacer()
            NavigationLink { VersionsView() } label: { Label("计划版本", systemImage: "clock.arrow.circlepath") }
        }
        WeekStrip(today: today)
        if let title = today.startTitle {
            Button(title) {
                if plan == nil { account.section = 2 }
                else if !today.completed && !(today.equipment_conflicts ?? []).isEmpty { conflict = true }
                else { start(today) }
            }.buttonStyle(ActionStyle(strong: !today.completed && plan?.type != "rest" && plan?.cancelled != true))
                .alert("这些动作缺器材", isPresented: $conflict) {
                    Button("返回调整", role: .cancel) {}
                    Button("照原计划练") { start(today) }
                } message: { Text((today.equipment_conflicts ?? []).joined(separator: "、")) }
        }
        if let session = today.session {
            NavigationLink { SessionView(id: session.id) } label: {
                DetailRow(session.date == today.date ? "今日动作" : "上次训练 · " + session.date,
                          session.title + " · " + number(session.volume) + " kg", icon: "dumbbell").tile()
            }
            NavigationLink("教练点评") { ReportView(id: session.id) }.buttonStyle(ActionStyle(strong: false))
            WorkoutList(session: session)
        }
    }
    func start(_ today: Today) {
        work.run {
            guard let revision = today.plan_revision, !revision.isEmpty else { throw Problem("请刷新今天的计划") }
            defer { account.refresh() }
            _ = try await account.api.fetch(Workout.self, "today/start", method: "POST", query: ["plan_revision":revision])
            focus = nil
        }
    }
    @ViewBuilder func active(_ session: Workout) -> some View {
        HStack {
            Text(session.title).font(.title.bold())
            Spacer()
            Menu("全部动作") {
                ForEach(session.ordered) { item in
                    Button("\(item.name) · \(item.sets.count)/\(item.count)" + (item.complete ? " ✓" : "")) { focus = item.id }
                }
            }
        }
        HStack {
            Text("已完成 \(session.done) / \(session.exercises.count) 个动作")
            Spacer()
            Text("容量 \(number(session.volume)) kg")
        }.hint()
        ProgressView(value: Double(session.done), total: Double(max(session.exercises.count,1))).tint(.brand)
        if let current = session.focus(focus) {
            ExerciseCard(ex: current, session: session, focused: true) { updated in
                let next = updated.focus(current.id, afterLogging: true)
                focus = next?.id
                if updated.allDone {
                    account.timer.stop()
                    if promptedSession != updated.id {
                        promptedSession = updated.id
                        allDone = true
                    }
                } else if let next, !current.kind.timed, current.rest_sec > 0 {
                    account.timer.start(session: session.id, next: next, seconds: current.rest_sec)
                } else { account.timer.stop() }
            }.id(current.id)
            if let next = session.next(after: current.id) {
                Button { focus = next.id } label: { DetailRow("下一动作", next.name).tile() }
            }
        }
        HStack {
            NavigationLink("问教练") { CoachView(thread: "session-\(session.id)") }.buttonStyle(ActionStyle(strong: false))
            Button("完成本次训练") { finishing = session }.buttonStyle(ActionStyle())
        }
        .alert("动作都练完了", isPresented: $allDone) {
            Button("继续训练", role: .cancel) {}
            Button("完成训练") { finishing = session }
        }
        NavigationLink("查看周计划") { WeekView() }
        NavigationLink("计划版本") { VersionsView() }
    }
}

struct WorkoutList: View {
    let session: Workout
    var body: some View {
        ForEach(session.ordered) { item in
            ExerciseCard(ex: item, session: session, focused: false) { _ in }
        }
    }
}

struct ExerciseCard: View {
    let ex: Exercise
    let session: Workout
    let focused: Bool
    let logged: (Workout) -> Void
    @Environment(Account.self) var account
    @State private var adjusting = false
    @State private var work = Work()
    @State private var deleting: Int?
    @State private var outcome: Workout?
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(focused ? "当前动作 · \(ex.kind.title)" : ex.kind.title).font(.caption.bold())
                Spacer()
                NavigationLink { GuideView(name: ex.name) } label: { Label("讲解", systemImage: "info.circle") }
                    .foregroundStyle(focused ? Color.brand : .action)
            }
            Text(ex.name).font(.title2.bold())
            Text(ex.complete ? "已完成 \(ex.sets.count) 组" : ex.prompt).font(.subheadline)
            if ex.target_source == "adopted" { Text("按上两次的记录加重").font(.caption) }
            if let notes = ex.notes, !notes.isEmpty { Text(notes).font(.subheadline).opacity(0.85) }
            if focused {
                HStack {
                    if !ex.kind.timed { Metric("目标重量", ex.target_weight > 0 ? number(ex.target_weight) + " kg" : "自重") }
                    Metric(ex.unit == "次" ? "目标次数" : "目标时长", ex.target_reps)
                    if ex.rest_sec > 0 { Metric("组间休息", "\(ex.rest_sec) 秒") }
                }
                HStack(spacing: 4) {
                    ForEach(0..<min(20,ex.count), id: \.self) { i in
                        Capsule().fill(i < ex.sets.count ? Color.brand : Color.white.opacity(0.2)).frame(height: 6)
                    }
                }
            }
            ForEach(Array(ex.sets.enumerated()), id: \.offset) { index, log in
                HStack {
                    Text("第 \(index + 1) 组").font(.caption)
                    Text(log.summary(unit: ex.unit)).font(.subheadline.bold())
                    Spacer()
                    if let id = log.id {
                        Button { deleting = id } label: { Image(systemName: "minus.circle") }
                            .accessibilityLabel("删除第 \(index+1) 组")
                    }
                }.padding(10).background(Color.well, in: RoundedRectangle(cornerRadius: 10)).foregroundStyle(Color.ink)
            }
            if focused && (ex.kind.timed || ex.unit == "秒") {
                if let watch = account.timer.countdown?.watch {
                    Button(watch.exercise == ex.id ? "查看动作计时" : "先结束正在计时的项目") {
                        account.timer.expanded = true
                    }.buttonStyle(ActionStyle())
                } else {
                    Button("开始动作计时") {
                        let target = min(7200,max(1,ex.target_reps.firstNumber ?? 1))
                        let duration = min(7200,target * (ex.kind.timed ? 60 : 1))
                        account.timer.start(session:session.id,next:ex,seconds:duration,timing:true)
                    }.buttonStyle(ActionStyle())
                    Button("手动填写") { adjusting = true }.foregroundStyle(Color.brand)
                }
            } else {
                if focused {
                    Button("调整重量 / 次数") { adjusting = true }.foregroundStyle(Color.brand)
                        .disabled(account.timer.countdown?.timing == true)
                }
                Button(session.active ? "记录这组" : "补记一组") { adjusting = true }
                    .buttonStyle(ActionStyle(strong:focused))
                    .disabled(session.active && account.timer.countdown?.timing == true)
            }
            ConfirmAction(title: "移除动作", message: "删除这次训练的「\(ex.name)」及其记录，原计划保留。") {
                remove("exercises/\(ex.id)")
            }.font(.caption)
        }.tile(focused ? .panel : .card).foregroundStyle(focused ? Color.white : .ink)
            .sheet(isPresented: $adjusting, onDismiss: {
                if let outcome { logged(outcome); self.outcome = nil; account.refresh() }
            }) {
                LogSetView(ex: ex) { value in outcome = value; adjusting = false }
            }
            .alert("删除这条记录？", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } })) {
                Button("取消", role: .cancel) {}
                Button("删除", role: .destructive) { if let deleting { remove("sets/\(deleting)") } }
            }.handling(work)
    }
    func remove(_ path: String) {
        work.run {
            _ = try await account.api.fetch(Workout.self, path, method: "DELETE")
            if account.timer.countdown?.session == session.id { account.timer.stop() }
            account.refresh()
        }
    }

}

struct LogSetView: View {
    let ex: Exercise
    let saved: (Workout) -> Void
    @Environment(Account.self) var account
    @State private var weight = ""
    @State private var reps = ""
    @State private var rpe = ""
    @State private var step = 2.5
    @State private var work = Work()
    @State private var key = UUID().uuidString
    @State private var pending: SetRequest?
    var body: some View {
        Page {
            Text(ex.name).font(.title.bold())
            Text(ex.prompt).hint()
            VStack(alignment: .leading, spacing: 14) {
                if !ex.kind.timed && !(ex.kind == .core && (ex.sets.last?.weight ?? ex.target_weight) <= 0) {
                    quantity("重量 kg", $weight, step)
                    Picker("增量", selection: $step) {
                        ForEach([0.25,0.5,1,2.5], id: \.self) { value in Text("\(number(value)) kg").tag(value) }
                    }.pickerStyle(.segmented)
                }
                quantity(ex.unit == "次" ? "次数" : "时长 · " + ex.unit, $reps, ex.unit == "次" || ex.kind == .stretch ? 1 : 5)
                if !ex.kind.timed {
                    Text("RPE · 可选").hint()
                    Picker("RPE",selection:$rpe) {
                        Text("—").tag("")
                        ForEach(6...10,id:\.self) { n in Text(String(n)).tag(String(n)) }
                    }.pickerStyle(.segmented)
                }
            }.disabled(pending != nil)
            Button(pending == nil ? "记录这组" : "重试同一组") {
                work.run {
                    guard let w = weight.decimalValue, (0...1000).contains(w), let n = Int(reps), n > 0,
                          rpe.isEmpty || (6...10).contains(rpe.decimalValue ?? 0) else { throw Problem("请检查重量、次数和 RPE") }
                    let request = pending ?? SetRequest(request_id: key, weight: ex.kind.timed ? 0 : w, reps: n, rpe: rpe.decimalValue)
                    pending = request
                    do {
                        let result = try await account.api.fetch(Workout.self, "exercises/\(ex.id)/sets", method: "POST", body: request)
                        account.remember(ex.name, step: step)
                        saved(result)
                    } catch let failure as ServerError {
                        if [400,422].contains(failure.status) { pending = nil }
                        throw failure
                    }
                }
            }.buttonStyle(ActionStyle())
        }.onAppear {
            weight = number(ex.sets.last?.weight ?? ex.target_weight)
            reps = String(ex.sets.last?.reps ?? ex.target_reps.firstNumber ?? 8)
            step = account.step(ex.name, weight: weight.decimalValue ?? 0)
        }.handling(work).presentationDetents([.large])
    }
    func quantity(_ title: String, _ value: Binding<String>, _ amount: Double) -> some View {
        HStack(alignment: .bottom) {
            Button { value.wrappedValue = number(max(0,(value.wrappedValue.decimalValue ?? 0) - amount)) }
            label: { Image(systemName: "minus.circle.fill").font(.largeTitle).frame(height: 48) }.accessibilityLabel("减少")
            EntryField(title, value, numeric: true).multilineTextAlignment(.center)
            Button { value.wrappedValue = number((value.wrappedValue.decimalValue ?? 0) + amount) }
            label: { Image(systemName: "plus.circle.fill").font(.largeTitle).frame(height: 48) }.accessibilityLabel("增加")
        }
    }
}

struct FinishView: View {
    let session: Workout
    let finished: (Int) -> Void
    @State private var notes = ""
    @State private var work = Work()
    @Environment(Account.self) var account
    var body: some View {
        Page {
            Text("完成本次训练？").font(.title2.bold())
            Text("已完成 \(session.done) / \(session.exercises.count) 个动作 · \(number(session.volume)) kg")
            if !session.allDone { Text("仍有未完成的动作，只保存实际记录。").hint() }
            Text("完成后查看教练点评，本次训练对话将在生成报告后清空。").hint()
            EntryField("训练感受（可选）", $notes)
            Button("确认完成") {
                work.run {
                    let request = FinishRequest(notes: notes.clean.isEmpty ? nil : notes.clean)
                    let saved = try await account.api.fetch(Workout.self, "sessions/\(session.id)/finish", method: "POST", body: request)
                    finished(saved.id)
                }
            }.buttonStyle(ActionStyle())
        }.handling(work).presentationDetents([.large])
    }
}

struct SessionView: View {
    let id: Int
    @Environment(Account.self) var account
    @Environment(\.dismiss) var dismiss
    @State private var work = Work()
    var body: some View {
        Remote(Workout.self, "sessions/\(id)") { session in
            Page {
                Text(session.title).font(.title.bold())
                Text("\(session.date) · \(session.minutes ?? 0) 分钟 · \(number(session.volume)) kg").hint()
                if let notes = session.notes, !notes.isEmpty { Text(notes) }
                if !session.active { NavigationLink("训练报告") { ReportView(id: id) }.buttonStyle(ActionStyle()) }
                NavigationLink("问教练") { CoachView(thread: "session-\(id)") }
                WorkoutList(session: session)
                ConfirmAction(title: "删除训练记录", message: "删除本场训练、每组记录和相关对话，无法恢复。") {
                    work.run {
                        try await account.api.delete("sessions/\(id)")
                        if account.timer.countdown?.session == id { account.timer.stop() }
                        dismiss()
                        account.refresh()
                    }
                }
            }
        }.screen("训练详情").handling(work)
    }
}
