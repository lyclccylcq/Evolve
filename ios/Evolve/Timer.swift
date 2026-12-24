import SwiftUI
import UserNotifications
#if os(iOS)
import ActivityKit
#endif

@MainActor @Observable
final class TimerStore {
    private let storage: String
    private let identifier = "evolve.countdown"
    private var generation = UUID()
    var countdown: Countdown?
    var expanded = false
    var completedExercise: Int?
    var notice: String?
    @ObservationIgnored private var expiration: Task<Void,Never>?

    init(scope: UUID) {
        storage = "timer-" + scope.uuidString
        if let restored = try? Vault.get(Countdown.self, storage), restored.remaining(at: Date()) > 0 || restored.timing {
            countdown = restored
            arm()
        } else { stop() }
    }

    func start(session: Int, next: Exercise, seconds: Int, timing: Bool = false) {
        guard seconds > 0 else { return }
        countdown = Countdown(deadline: Date().addingTimeInterval(Double(seconds)), total: seconds,
                              session: session, label: next.name, detail: next.prompt)
        if timing {
            countdown?.watch = Stopwatch(exercise:next.id,weight:next.target_weight,minutes:next.kind.timed,
                                         requestID:UUID(),start:Date())
        }
        expanded = true
        arm()
    }
    func toggle() {
        guard var value = countdown, var watch = value.watch, !watch.submitted else { return }
        let now = Date()
        watch.toggle(at:now)
        value.watch = watch
        value.deadline = now.addingTimeInterval(Double(value.total) - watch.accumulated)
        countdown = value
        arm()
    }
    func finish(_ api: API) async throws {
        guard var value = countdown, var watch = value.watch else { return }
        let request = watch.finish(at:Date())
        value.watch = watch
        countdown = value
        arm()
        let session = try await api.fetch(Workout.self, "exercises/\(watch.exercise)/sets", method:"POST", body:request)
        guard countdown?.watch?.requestID == watch.requestID else { return }
        completedExercise = session.focus(watch.exercise,afterLogging:true)?.id
        if session.active, !watch.minutes, let current = session.exercises.first(where: { $0.id == watch.exercise }),
           !current.complete, current.rest_sec > 0 {
            start(session:session.id,next:current,seconds:current.rest_sec)
        } else { stop() }
    }
    func extend() {
        guard let countdown, countdown.deadline > Date() else { return }
        self.countdown?.extend()
        arm()
    }
    func arm() {
        guard let value = countdown else { return }
        try? Vault.put(value, storage)
        generation = UUID()
        let ticket = generation
        let center = UNUserNotificationCenter.current()
        center.removePendingNotificationRequests(withIdentifiers: [identifier])
        let title = value.timing ? "动作计时" : "组间休息"
        expiration?.cancel()
        if let watch = value.watch, watch.start == nil || watch.alerted {
            endLive()
            return
        }
        expiration = Task {
            do {
                try await Task.sleep(for: .seconds(max(0, value.deadline.timeIntervalSinceNow)))
                if ticket == generation { expire() }
            } catch {}
        }
        #if os(iOS)
        updateLive(value, title: title)
        #endif
        Task {
            do {
                let allowed = try await center.requestAuthorization(options: [.alert, .sound])
                guard generation == ticket else { return }
                guard allowed else { notice = "通知未开启，锁屏时可能无法提醒"; return }
                let remaining = value.deadline.timeIntervalSinceNow
                guard remaining > 0 else { return }
                let content = UNMutableNotificationContent()
                content.title = "Evolve"
                content.body = value.timing ? "达到目标时长，请核对后结束并记录" : "休息结束，准备下一组"
                content.sound = .default
                let when = UNTimeIntervalNotificationTrigger(timeInterval: max(1,remaining), repeats: false)
                try await center.add(UNNotificationRequest(identifier: identifier, content: content, trigger: when))
                if generation == ticket { notice = nil }
            } catch { if generation == ticket { notice = "系统未能安排提醒" } }
        }
    }

    func stop(keepAlert: Bool = false) {
        generation = UUID()
        expiration?.cancel()
        expanded = false
        countdown = nil
        try? Vault.remove(storage)
        if !keepAlert {
            let center = UNUserNotificationCenter.current()
            center.removePendingNotificationRequests(withIdentifiers: [identifier])
            center.removeDeliveredNotifications(withIdentifiers: [identifier])
        }
        endLive()
    }
    private func endLive() {
        #if os(iOS)
        for live in Activity<RestAttributes>.activities { Task { await live.end(nil, dismissalPolicy: .immediate) } }
        #endif
    }
    func expire() {
        guard let countdown, countdown.remaining(at: Date()) == 0 else { return }
        if let watch = countdown.watch, watch.start == nil || watch.alerted { return }
        #if os(iOS)
        let active = UIApplication.shared.applicationState == .active
        if active { UINotificationFeedbackGenerator().notificationOccurred(.success) }
        #else
        let active = true
        #endif
        if countdown.timing {
            self.countdown?.watch?.alerted = true
            if let current = self.countdown { try? Vault.put(current,storage) }
            endLive()
        } else { stop(keepAlert: !active) }
    }
    func observe() async {
        #if os(iOS)
        for await _ in NotificationCenter.default.notifications(named: UIApplication.didBecomeActiveNotification) { expire() }
        #endif
    }
    #if os(iOS)
    func updateLive(_ value: Countdown, title: String) {
        let enabled = UserDefaults.standard.object(forKey: "liveTimer") as? Bool ?? true
        let state = RestAttributes.ContentState(range: value.deadline.addingTimeInterval(-Double(value.total))...value.deadline)
        let content = ActivityContent(state: state, staleDate: value.deadline)
        let activities = Activity<RestAttributes>.activities
        for live in activities {
            if enabled && live.attributes.title == title {
                Task { await live.update(content) }
                return
            }
            Task { await live.end(nil, dismissalPolicy: .immediate) }
        }
        if enabled && ActivityAuthorizationInfo().areActivitiesEnabled {
            _ = try? Activity.request(attributes: RestAttributes(title: title), content: content, pushType: nil)
        }
    }
    #endif
}

struct TimerStrip: View {
    @Environment(Account.self) var account
    var body: some View {
        let timer = account.timer
        if let value = timer.countdown {
            HStack {
                Button { timer.expanded = true } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(value.label).font(.caption).lineLimit(1)
                        if let watch = value.watch {
                            TimelineView(.periodic(from:.now,by:1)) { tick in
                                Text(Countdown.clock(Int(watch.elapsed(tick.date)))).monospacedDigit().font(.title3.bold())
                            }
                        } else { Text(value.deadline, style: .timer).monospacedDigit().font(.title3.bold()) }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }
                if let watch = value.watch {
                    if !watch.submitted { Button(watch.start == nil ? "继续" : "暂停") { timer.toggle() } }
                    Button("记录") { timer.expanded = true }
                } else {
                    Button("+30 秒") { timer.extend() }
                    Button("结束") { timer.stop() }
                }
            }.padding(.horizontal, 20).padding(.vertical, 10).foregroundStyle(.white).background(Color.panel)
        }
    }
}

struct RestView: View {
    @State private var work = Work()
    @Environment(Account.self) var account
    var body: some View {
        let timer = account.timer
        NavigationStack {
            if let value = timer.countdown {
                ScrollView {
                    VStack(spacing: 24) {
                        HStack {
                            Button("返回训练") { timer.expanded = false }
                            Spacer()
                            Text(value.timing ? "动作计时" : "组间休息").bold()
                        }
                        VStack(alignment: .leading, spacing: 8) {
                            Text(value.timing ? "计时动作" : "下一组动作").font(.caption).foregroundStyle(.secondary)
                            Text(value.label).font(.title.bold())
                            Text(value.detail).font(.subheadline)
                            NavigationLink("查看讲解") { GuideView(name: value.label) }.foregroundStyle(Color.brand)
                        }.tile(.rgb(0x2B322C))
                        TimelineView(.periodic(from: .now, by: 1)) { date in
                            let seconds = value.watch.map { Int($0.elapsed(date.date)) } ?? value.remaining(at: date.date)
                            ZStack {
                                Circle().stroke(Color.rgb(0x485149), lineWidth: 10)
                                Circle().trim(from: 0, to: min(1, CGFloat(seconds)/CGFloat(max(1,value.total))))
                                    .stroke(Color.brand, style: StrokeStyle(lineWidth: 10, lineCap: .round)).rotationEffect(.degrees(-90))
                                VStack(spacing: 8) {
                                    Text(value.timing ? (value.watch?.start == nil ? "已暂停" : "已用时间") : "剩余时间")
                                    Text(Countdown.clock(seconds)).font(.system(size: 60, weight: .bold, design: .rounded)).monospacedDigit()
                                    Text((value.timing ? "目标 " : "共 ") + Countdown.clock(value.total)).foregroundStyle(.secondary)
                                }
                            }.frame(maxWidth: 290).aspectRatio(1, contentMode: .fit).padding()
                        }
                        if let notice = timer.notice { Text(notice).font(.caption) }
                        if let watch = value.watch {
                            HStack {
                                if !watch.submitted {
                                    Button(watch.start == nil ? "继续" : "暂停") { timer.toggle() }.buttonStyle(ActionStyle(strong:false))
                                }
                                Button(watch.submitted ? "重试同一条记录" : "结束并记录") {
                                    work.run { try await timer.finish(account.api); account.refresh() }
                                }.buttonStyle(ActionStyle())
                            }
                            ConfirmAction(title:"放弃计时",message:"未提交的时长不会保存。") { timer.stop(); account.refresh() }
                        } else {
                            HStack {
                                Button("+30 秒") { timer.extend() }.buttonStyle(ActionStyle(strong: false))
                                Button("结束休息") { timer.stop() }.buttonStyle(ActionStyle())
                            }
                        }
                    }.padding(22)
                }.background(Color.rgb(0x1B1F1C).ignoresSafeArea())
            }
        }.preferredColorScheme(.dark).handling(work)
    }
}
