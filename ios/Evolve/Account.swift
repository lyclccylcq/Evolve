import SwiftUI
import Security

enum Vault {
    private static func query(_ key: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: Bundle.main.bundleIdentifier ?? "Evolve",
         kSecAttrAccount as String: key]
    }
    static func get<T: Decodable>(_ type: T.Type, _ key: String) throws -> T? {
        var options = query(key)
        options[kSecReturnData as String] = true
        var value: CFTypeRef?
        let status = SecItemCopyMatching(options as CFDictionary, &value)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = value as? Data else { throw Problem("请解锁设备后重新打开 Evolve") }
        return try JSONDecoder().decode(type, from: data)
    }
    static func put<T: Encodable>(_ value: T, _ key: String) throws {
        let fields: [String:Any] = [kSecValueData as String: try JSONEncoder().encode(value),
                                    kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly]
        let item = query(key)
        var status = SecItemUpdate(item as CFDictionary, fields as CFDictionary)
        if status == errSecItemNotFound {
            status = SecItemAdd(item.merging(fields) { _, new in new } as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw Problem("本机钥匙串写入失败，请妥善保存口令") }
    }
    static func remove(_ key: String) throws {
        let status = SecItemDelete(query(key) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw Problem("未能清除本机登录信息，请重试") }
    }
}

@MainActor @Observable
final class Login {
    var account: Account?
    var error: String?
    var lastAddress = ""
    init() { restore() }
    func restore() {
        do {
            if let saved = try Vault.get(Credentials.self, "account") { account = Account(saved) }
        } catch { self.error = error.localizedDescription }
    }
    func accept(_ credentials: Credentials) throws {
        try Vault.put(credentials, "account")
        account?.close()
        account = Account(credentials)
    }
    func logout() throws {
        try Vault.remove("account")
        lastAddress = account?.credentials.server.absoluteString ?? ""
        account?.close()
        account = nil
    }
}

@MainActor @Observable
final class Account {
    let api: API
    var credentials: Credentials
    var section = 0
    var revision = UUID()
    @ObservationIgnored private var drafts: [String:ChatDraft] = [:]
    func clearDrafts() { drafts.removeAll() }
    func draft(for thread: String) -> ChatDraft {
        if let draft = drafts[thread] { return draft }
        let created = ChatDraft()
        drafts[thread] = created
        return created
    }
    let timer: TimerStore
    private let mealKey: String
    private(set) var pendingMeal: MealRequest?
    private(set) var sendingMeal = false
    var stepKey: String { "steps-" + credentials.scope.uuidString }

    init(_ credentials: Credentials) {
        self.credentials = credentials
        api = API(credentials.server, token: credentials.token)
        timer = TimerStore(scope: credentials.scope)
        mealKey = "meal-" + credentials.scope.uuidString
        pendingMeal = try? Vault.get(MealRequest.self, mealKey)
    }

    func close() {
        api.invalidate()
        timer.stop()
        clearDrafts()
        try? forgetMeal()
        try? Vault.remove(stepKey)
    }

    func forgetMeal() throws {
        try Vault.remove(mealKey)
        pendingMeal = nil
    }
    func confirmMeal(_ request: MealRequest) async throws {
        guard !sendingMeal, pendingMeal == nil || pendingMeal?.request_id == request.request_id else {
            throw Problem("请先核对上一餐")
        }
        // Save the exact same payload before the first send, including its idempotency key.
        try Vault.put(request, mealKey)
        pendingMeal = request
        sendingMeal = true
        defer { sendingMeal = false }
        do {
            _ = try await api.fetch(Meal.self, "meals/confirm", method: "POST", body: request)
            try forgetMeal()
            refresh()
        } catch let error as ServerError {
            if [400,422].contains(error.status) { try forgetMeal() }
            throw error
        }
    }
    func refresh() { revision = UUID() }
    func step(_ name: String, weight: Double) -> Double {
        let steps = try? Vault.get([String:Double].self, stepKey)
        return steps?[name] ?? (weight >= 20 ? 2.5 : 1)
    }
    func remember(_ name: String, step: Double) {
        var steps = (try? Vault.get([String:Double].self, stepKey)) ?? [:]
        steps[name] = step
        try? Vault.put(steps, stepKey)
    }
    func finishGuide(section: Int) throws {
        var updated = credentials
        updated.guide = false
        try Vault.put(updated, "account")
        self.section = section
        credentials = updated
    }
    func copyToken() {
        #if os(iOS)
        UIPasteboard.general.setItems([["public.utf8-plain-text": credentials.token]],
                                      options: [.localOnly: true, .expirationDate: Date().addingTimeInterval(90)])
        #endif
    }
}

@main
struct EvolveApp: App {
    @State private var login = Login()
    @AppStorage("appearance") private var appearance = "system"
    @Environment(\.scenePhase) var phase
    var body: some Scene {
        WindowGroup {
            Group {
                if let account = login.account {
                    Group {
                        if account.credentials.guide { NavigationStack { QuickStart(first: true) } }
                        else { MainTabs() }
                    }.id(account.credentials.scope).environment(account)
                } else { Welcome() }
            }
            .environment(login).environment(\.locale, Locale(identifier: "zh_Hans_CN"))
            .tint(.action).foregroundStyle(Color.ink).background(Color.paper)
            .preferredColorScheme(appearance == "dark" ? .dark : appearance == "light" ? .light : nil)
            .overlay {
                if phase != .active {
                    ZStack { Color.paper.ignoresSafeArea(); Text("Evolve").font(.largeTitle.bold()).foregroundStyle(Color.action) }
                }
            }
        }
    }
}

struct MainTabs: View {
    @Environment(Account.self) var account
    private let labels = ["训练","饮食","教练","统计","我的"]
    private let icons = ["dumbbell.fill","fork.knife","sparkles","chart.bar.fill","person.fill"]
    var body: some View {
        @Bindable var timer = account.timer
        VStack(spacing: 0) {
            NavigationStack {
                switch account.section {
                case 1: DietView()
                case 2: CoachView(thread: "coach")
                case 3: StatsView()
                case 4: MyPage()
                default: TrainingView()
                }
            }.id(account.section)
            TimerStrip()
            HStack(spacing: 0) {
                ForEach(0..<5, id: \.self) { index in
                    let active = account.section == index
                    Button {
                        account.section = index
                    } label: {
                        VStack(spacing: 3) {
                            Image(systemName: icons[index]).font(.system(size: 19, weight: .medium))
                                .frame(width: 56, height: 32).background(active ? Color.soft : .clear, in: Capsule())
                            Text(labels[index]).font(.caption.weight(active ? .bold : .regular))
                        }.foregroundStyle(active ? Color.action : .muted).frame(maxWidth: .infinity)
                            .contentShape(Rectangle())
                    }.accessibilityAddTraits(active ? .isSelected : [])
                }
            }.padding(.vertical, 7).background(Color.paper).overlay(alignment: .top) { Divider() }
        }
        .sheet(isPresented: $timer.expanded) { RestView() }
        .task { await account.timer.observe() }
    }
}

struct Welcome: View {
    @Environment(Login.self) var login
    @State private var existing = false
    @State private var address = ""
    @State private var token = ""
    @State private var name = ""
    @State private var code = ""
    @State private var work = Work()
    @State private var joining = false
    @AppStorage("admission") private var client = ""
    @AppStorage("joiningUnconfirmed") private var uncertain = false

    var body: some View {
        Page {
            Text("Evolve").font(.title.bold()).foregroundStyle(Color.action).padding(.top, 38)
            Text("让训练更有方向").font(.largeTitle.bold())
            Text("记录每次进步，让教练根据你的目标、身体资料和器材安排训练。").hint()
            Picker("账号", selection: $existing) {
                Text("邀请码加入").tag(false)
                Text("原账号登录").tag(true)
            }.pickerStyle(.segmented).padding(.vertical, 8)
            EntryField("Evolve 服务器", $address).literal()
            if existing {
                SecureField("访问口令", text: $token).literal().field()
            } else {
                SecureField("邀请码", text: $code).literal().field()
                EntryField("你的名字", $name)
                Text("已有账号请用原口令登录。邀请码会创建新账号。").hint()
                if uncertain {
                    Text("上次加入可能已完成。请先联系管理员核对账号和恢复口令。").foregroundStyle(Color.action)
                }
            }
            Button(existing ? "登录原账号" : "加入并开始使用") {
                if !existing && uncertain { joining = true } else { submit() }
            }.buttonStyle(ActionStyle())
            .alert("确定需要重新加入？", isPresented: $joining) {
                Button("取消", role: .cancel) {}
                Button("已核对，创建账号") { submit() }
            }
            if let error = login.error {
                Text(error).hint()
                Button("重试读取登录信息") { login.restore() }
            }
        }.handling(work)
        .onAppear {
            if client.isEmpty { client = UUID().uuidString.lowercased() }
            existing = !login.lastAddress.isEmpty || uncertain
            address = !login.lastAddress.isEmpty ? login.lastAddress :
                (Bundle.main.object(forInfoDictionaryKey: "EvolveServer") as? String ?? "")
        }
    }

    func submit() {
        work.run {
            let server = try Credentials.endpoint(address)
            let api = API(server, token: existing ? token.clean : "")
            defer { api.invalidate() }
            let guide: Bool
            if existing {
                guard !token.clean.isEmpty, !token.clean.contains(where: \.isWhitespace) else { throw Problem("请核对访问口令") }
                let profile = try await api.profile()
                guide = profile.isEmpty
            } else {
                guard (1...20).contains(name.clean.count), !code.clean.isEmpty else { throw Problem("请输入邀请码和 1 至 20 字的名字") }
                uncertain = true
                do {
                    let result = try await api.fetch(Admission.self, "join", method: "POST",
                                                     body: ["name":name.clean,"code":code.clean,"client_id":client])
                    guard !result.token.clean.isEmpty else { throw Problem("未收到口令，请联系管理员确认账号") }
                    token = result.token.clean
                    guide = true
                } catch let error as ServerError {
                    if error.status < 500 { uncertain = false }
                    throw error
                }
            }
            existing = true
            try login.accept(Credentials(server: server, token: token.clean, guide: guide, scope: UUID()))
            uncertain = false
        }
    }
}

struct QuickStart: View {
    let first: Bool
    @Environment(Account.self) var account
    @Environment(\.dismiss) var dismiss
    @State private var work = Work()
    var body: some View {
        Page {
            Text("准备好，开始进步").font(.largeTitle.bold())
            Text("01  保存访问口令").font(.headline)
            Text("换机或重装时，用原口令恢复账号。请保存到密码管理器，丢失时联系管理员重置。").hint()
            Button("复制我的访问口令") { account.copyToken(); work.notice = "口令已复制，90 秒后从剪贴板移除" }.buttonStyle(ActionStyle(strong: false))
            Text("02  连接自己的 AI 教练").font(.headline)
            Text("手动记组、记餐无需配置 AI。使用 AI 时，相关记录及提交的照片会发送给你选择的服务商，费用由你的 API 账户承担。").hint()
            NavigationLink { AISettings() } label: { DetailRow("配置个人 AI API", icon: "sparkles") }
            Text("03  告诉教练你的情况").font(.headline)
            NavigationLink { ProfileEditor() } label: { DetailRow("完善身体与训练资料", icon: "person") }
            NavigationLink { EquipmentView() } label: { DetailRow("选择我能使用的器材", icon: "dumbbell") }
            Text("04  和教练制定第一份计划").font(.headline)
            Button("去和教练聊聊") { go(2) }.buttonStyle(ActionStyle(strong: false))
            Text("05  从今天的一组开始").font(.headline)
            Button("先进入今日训练") { go(0) }.buttonStyle(ActionStyle())
        }.screen("Evolve · 入门指南").handling(work)
    }
    func go(_ section: Int) {
        work.run {
            if first { try account.finishGuide(section: section) }
            else { dismiss(); account.section = section }
        }
    }
}
