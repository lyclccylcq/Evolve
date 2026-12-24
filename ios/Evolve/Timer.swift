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
    var notice: String?
    private var expiration: Task<Void,Never>?

    init(scope: UUID) {
        storage = "timer-" + scope.uuidString
        if let restored = try? Vault.get(Countdown.self, storage), restored.remaining(at: Date()) > 0 {
            countdown = restored
            arm()
        } else { stop() }
    }

    func start(session: Int, next: Exercise, seconds: Int, stretch: Bool = false) {
        guard seconds > 0 else { return }
        countdown = Countdown(deadline: Date().addingTimeInterval(Double(seconds)), total: seconds,
                              session: session, label: next.name, detail: next.prompt, stretch: stretch)
        expanded = true
        arm()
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
        let title = value.stretch ? "动作计时" : "组间休息"
        expiration?.cancel()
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
                content.body = value.stretch ? "计时结束，请核对实际时长并记录" : "休息结束，准备下一组"
                content.sound = .default
                let when = UNTimeIntervalNotificationTrigger(timeInterval: max(1,remaining), repeats: false)
                try await center.add(UNNotificationRequest(identifier: identifier, content: content, trigger: when))
                if generation == ticket { notice = nil }
            } catch { if generation == ticket { notice = "系统未能安排提醒" } }
        }
    }

    func stop() {
        generation = UUID()
        expiration?.cancel()
        expanded = false
        countdown = nil
        try? Vault.remove(storage)
        let center = UNUserNotificationCenter.current()
        center.removePendingNotificationRequests(withIdentifiers: [identifier])
        center.removeDeliveredNotifications(withIdentifiers: [identifier])
        #if os(iOS)
        for live in Activity<RestAttributes>.activities { Task { await live.end(nil, dismissalPolicy: .immediate) } }
        #endif
    }
    func expire() {
        guard let countdown, countdown.remaining(at: Date()) == 0 else { return }
        #if os(iOS)
        if UIApplication.shared.applicationState == .active { UINotificationFeedbackGenerator().notificationOccurred(.success) }
        #endif
        stop()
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
                        Text(value.deadline, style: .timer).monospacedDigit().font(.title3.bold())
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }
                Button("+30 秒") { timer.extend() }
                Button("结束") { timer.stop() }
            }.padding(.horizontal, 20).padding(.vertical, 10).foregroundStyle(.white).background(Color.panel)
        }
    }
}

struct RestView: View {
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
                            Text(value.stretch ? "动作计时" : "组间休息").bold()
                        }
                        VStack(alignment: .leading, spacing: 8) {
                            Text(value.stretch ? "计时动作" : "下一组动作").font(.caption).foregroundStyle(.secondary)
                            Text(value.label).font(.title.bold())
                            Text(value.detail).font(.subheadline)
                            NavigationLink("查看讲解") { GuideView(name: value.label) }.foregroundStyle(Color.brand)
                        }.tile(.rgb(0x2B322C))
                        TimelineView(.periodic(from: .now, by: 1)) { date in
                            let seconds = value.remaining(at: date.date)
                            ZStack {
                                Circle().stroke(Color.rgb(0x485149), lineWidth: 10)
                                Circle().trim(from: 0, to: min(1, CGFloat(seconds)/CGFloat(max(1,value.total))))
                                    .stroke(Color.brand, style: StrokeStyle(lineWidth: 10, lineCap: .round)).rotationEffect(.degrees(-90))
                                VStack(spacing: 8) {
                                    Text("剩余时间")
                                    Text(Countdown.clock(seconds)).font(.system(size: 60, weight: .bold, design: .rounded)).monospacedDigit()
                                    Text("共 " + Countdown.clock(value.total)).foregroundStyle(.secondary)
                                }
                            }.frame(maxWidth: 290).aspectRatio(1, contentMode: .fit).padding()
                        }
                        if let notice = timer.notice { Text(notice).font(.caption) }
                        HStack {
                            Button("+30 秒") { timer.extend() }.buttonStyle(ActionStyle(strong: false))
                            Button(value.stretch ? "结束计时" : "结束休息") { timer.stop() }.buttonStyle(ActionStyle())
                        }
                    }.padding(22)
                }.background(Color.rgb(0x1B1F1C).ignoresSafeArea())
            }
        }.preferredColorScheme(.dark)
    }
}
