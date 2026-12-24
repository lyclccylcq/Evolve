import SwiftUI

@MainActor @Observable
final class ChatDraft {
    var text = ""
    var photo: Data?
    var request: String?
    var sending = false
    var warning: String?
    func clear() {
        text = ""
        photo = nil
        request = nil
        warning = nil
    }
    func send(to thread: String, using api: API) async {
        guard !sending else { return }
        guard text.clean.count <= 4000 else { warning = "每次最多发送 4000 字"; return }
        let key = request ?? UUID().uuidString
        sending = true
        request = key
        warning = nil
        defer { sending = false }
        do {
            var body = ["message":text.clean]
            if let photo { body["image_base64"] = photo.base64EncodedString() }
            let path = "chat/" + thread + "/tasks" + (photo == nil ? "" : "/photo")
            let result = try await api.fetch(CoachTask.self, path, method: "POST", body: body, key: key)
            guard result.id == key else { throw Problem("任务结果待核对") }
            if request == key { clear() }
        } catch {
            guard request == key else { return }
            if let failure = error as? ServerError, [400,401,422,429].contains(failure.status) { request = nil }
            warning = error.localizedDescription
        }
    }
}

struct CoachView: View {
    let thread: String
    @Environment(Account.self) var account
    var body: some View {
        Conversation(thread: thread, draft: account.draft(for: thread))
    }
}

struct Conversation: View {
    let thread: String
    @Bindable var draft: ChatDraft
    @Environment(Account.self) var account
    @Environment(\.scenePhase) var phase
    @State private var messages: [Message] = []
    @State private var tasks: [CoachTask] = []
    @State private var ticket = UUID()
    @State private var work = Work()
    @State private var loadingError: String?
    @State private var lastDay = ""
    @State private var expanded = false
    @State private var photoPanel = false
    @State private var controlKeys: [String:String] = [:]

    var pending: [CoachTask] { tasks.filter(\.pending) }
    var body: some View {
        VStack(spacing: 10) {
            HStack {
                Text(thread == "coach" ? "教练" : "训练对话").font(.title.bold())
                Spacer()
                Button(pending.isEmpty ? "任务" : "任务 \(pending.count)") { expanded = true }
                NavigationLink("AI 设置") { AISettings() }
            }.padding(.horizontal)
            if let error = loadingError {
                HStack { Text(error).hint(); Button("重试") { Task { await refresh(history: true) } } }
            }
            history
            if let task = pending.first ?? tasks.last, task.state != "done", task.state != "cancelled" {
                Button { expanded = true } label: {
                    DetailRow(task.title, String(task.message.prefix(45)), icon: "clock").padding(.horizontal)
                }
            }
            if let warning = draft.warning {
                Text(warning).hint().padding(.horizontal)
                if draft.request != nil {
                    Button("已核对任务，放弃这份草稿") { draft.clear() }
                }
            }
            composer
        }.background(Color.paper.ignoresSafeArea())
            .task(id: phase) {
                guard phase == .active else { return }
                await refresh(history: true)
                while !Task.isCancelled {
                    do { try await Task.sleep(for: .seconds(pending.isEmpty ? 12 : 2)) } catch { break }
                    await refresh(history: false)
                }
            }
            .sheet(isPresented: $expanded) { taskList }
            .handling(work)
    }
    var history: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 16) {
                    if messages.isEmpty && pending.isEmpty {
                        Text(thread == "coach" ? "可以请教练制定一周计划，或说说今天想练什么。" : "可以向教练询问本次训练的动作和目标。").hint().tile()
                        NavigationLink("计划复核与自动适配") { ReviewView() }
                    }
                    ForEach(messages) { item in
                        if item.role == "user" {
                            HStack {
                                Spacer(minLength: 40)
                                Text(item.content).textSelection(.enabled).padding(13)
                                    .background(Color.well, in: RoundedRectangle(cornerRadius: 17))
                            }
                        } else { MarkdownText(item.content) }
                    }
                    ForEach(pending) { item in
                        Button { expanded = true } label: {
                            DetailRow((item.photo ? "[照片] " : "") + item.message, item.title + " · \(item.elapsed_ms / 1000) 秒").tile()
                        }
                    }
                    Color.clear.frame(height: 1).id("end")
                }.padding()
            }.scrollDismissesKeyboard(.interactively)
                .refreshable { await refresh(history: true) }
                .onChange(of: messages.last?.id) { _, _ in proxy.scrollTo("end", anchor: .bottom) }
                .onChange(of: pending.count) { _, _ in proxy.scrollTo("end", anchor: .bottom) }
        }
    }
    var composer: some View {
        VStack(alignment: .leading, spacing: 8) {
            if photoPanel || draft.photo != nil {
                PhotoInput(data: $draft.photo).disabled(draft.request != nil)
                Text("照片仅用于这次提问，发送给你配置的服务商。").hint()
            }
            HStack(alignment: .center, spacing: 12) {
                Button { photoPanel.toggle() } label: { Image(systemName: "camera").font(.title2) }.accessibilityLabel("拍照提问")
                TextField(draft.photo == nil ? "和教练说点什么…" : "想问这张照片什么？", text: $draft.text, axis: .vertical)
                    .lineLimit(1...6).field().disabled(draft.request != nil)
                Button { send() } label: {
                    Image(systemName: draft.request == nil ? "arrow.up.circle.fill" : "arrow.clockwise.circle.fill")
                        .font(.system(size: 39)).foregroundStyle(Color.action)
                }.disabled(draft.text.clean.isEmpty && draft.photo == nil)
                    .accessibilityLabel(draft.request == nil ? "发送" : "重试同一条任务")
            }
        }.padding(.horizontal).padding(.bottom,8).disabled(draft.sending)
    }
    var taskList: some View {
        NavigationStack {
            Page {
                if tasks.isEmpty { Text("暂无任务").hint() }
                ForEach(pending + tasks.filter { !$0.pending }.reversed()) { task in
                    VStack(alignment: .leading, spacing: 9) {
                        Text(task.title).font(.headline)
                        Text((task.photo ? "[照片] " : "") + task.message)
                        Text("用时 \(task.elapsed_ms/1000) 秒").hint()
                        if let reply = task.result?.reply ?? task.detail, !reply.isEmpty { MarkdownText(reply) }
                        if let why = ServerError.reason(task.result?.diagnosis ?? task.code) { Text(why).hint() }
                        ForEach(Array((task.result?.actions ?? []).enumerated()), id: \.offset) { _, item in
                            let status = item.uncertain == true ? "待核对" : (item.changed == true ? "已修改" : (item.status == "failed" ? "未执行成功" : "未修改"))
                            Text([status,item.summary,item.detail,item.suggestion].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")).hint()
                        }
                        HStack {
                            if ["queued","paused"].contains(task.state) {
                                Button("取消任务", role: .destructive) { control(task,"cancel") }
                            }
                            if task.state == "paused" { Button("确认继续") { control(task,"resume") } }
                            if task.canRetry {
                                ConfirmAction(title: "重新执行", message: "确认原指令没有写入后再执行。", destructive: false) { control(task,"retry") }
                            }
                        }
                    }.tile()
                }
                ConfirmAction(title: "清空本次对话", message: "清空当前对话及相关任务，已保存的训练和饮食不会撤销。") {
                    work.run {
                        try await account.api.delete("chat/" + thread)
                        messages = []
                        tasks = []
                        expanded = false
                        draft.clear()
                        await refresh(history: true)
                    }
                }
            }.screen("教练任务").toolbar { Button("关闭") { expanded = false } }.handling(work)
        }
    }
    func refresh(history: Bool) async {
        let tag = UUID()
        ticket = tag
        let day = LocalDay.key(Date())
        if thread == "coach", day != lastDay { messages = []; tasks = [] }
        do {
            let list = try await account.api.fetch([CoachTask].self, "ai/tasks", query: ["thread":thread])
            guard ticket == tag else { return }
            let changed = list.map { $0.id + $0.state } != tasks.map { $0.id + $0.state }
            if history || changed || day != lastDay || loadingError != nil {
                let loaded = try await account.api.fetch([Message].self, "chat/" + thread)
                guard ticket == tag else { return }
                messages = loaded
                lastDay = day
            }
            tasks = list
            if list.contains(where: { $0.id == draft.request }) { draft.clear() }
            loadingError = nil
        } catch is CancellationError { }
        catch { if tag == ticket { loadingError = error.localizedDescription } }
    }
    func send() {
        Task {
            await draft.send(to: thread, using: account.api)
            if draft.photo == nil { photoPanel = false }
            await refresh(history: true)
        }
    }
    func control(_ task: CoachTask, _ action: String) {
        work.run {
            let id = task.id + action
            let key = controlKeys[id] ?? UUID().uuidString
            controlKeys[id] = key
            _ = try await account.api.fetch(CoachTask.self, "ai/tasks/\(task.id)/\(action)", method: "POST", key: key)
            controlKeys[id] = nil
            await refresh(history: true)
        }
    }
}

struct AISettings: View {
    @Environment(Account.self) var account
    @State private var work = Work()
    @State private var saved: AIStatus?
    @State private var address = ""
    @State private var model = ""
    @State private var key = ""
    @State private var kind = "responses"
    @State private var vision = false
    var body: some View {
        Page {
            Text(saved?.message ?? "配置个人 AI API").font(.headline)
            Text("Key 按账号加密保存在 Evolve 服务器。测试、教练、报告和复核可能产生费用。启用图片后，测试会发送合成测试图。").hint()
            Button("填入 DeepSeek 配置示例") {
                address = "https://api.deepseek.com"
                model = "deepseek-flash"
                kind = "chat_completions"
                key = ""
                vision = false
            }
            EntryField("API 根地址", $address).literal()
            SecureField(saved?.api_key_saved == true ? "Key 已保存 · 不改可留空" : "API Key", text: $key).literal().field()
            EntryField("模型", $model).literal()
            Picker("协议", selection: $kind) {
                Text("Responses").tag("responses")
                Text("Chat Completions").tag("chat_completions")
            }.pickerStyle(.segmented)
            Toggle("支持图片输入", isOn: $vision)
            Button("测试连接") { submit(false) }.buttonStyle(ActionStyle(strong: false))
            Button("测试并保存") { submit(true) }.buttonStyle(ActionStyle())
            if saved?.api_key_saved == true {
                ConfirmAction(title: "删除个人 AI 配置", message: "保留训练记录，后续使用需要重新配置。") {
                    work.run {
                        let status = try await account.api.fetch(AIStatus.self,"ai/config",method:"DELETE")
                        apply(status)
                    }
                }
            }
        }.screen("AI 教练设置").handling(work)
            .task { work.run { apply(try await account.api.fetch(AIStatus.self,"ai/config")) } }
            .onDisappear { key = "" }
    }
    func apply(_ value: AIStatus) {
        saved = value
        address = value.base_url ?? ""
        model = value.model ?? ""
        key = ""
        kind = value.protocol ?? "responses"
        vision = value.vision ?? false
    }
    func submit(_ persist: Bool) {
        work.run {
            let request = try AIRequest(address: address, model: model, kind: kind, vision: vision, key: key, saved: saved)
            if persist {
                let result = try await account.api.fetch(AIStatus.self, "ai/config", method:"PUT", body:request)
                guard result.configured else { throw Problem("保存结果待核对，请重新打开设置") }
                apply(result)
                work.notice = "测试通过，已保存"
            } else {
                let result = try await account.api.fetch(Ack.self, "ai/config/test", method:"POST", body:request)
                guard result.ok == true else { throw Problem("测试未通过") }
                work.notice = (result.message ?? "测试通过") + "，尚未保存"
            }
        }
    }
}
