import SwiftUI
import UserNotifications

struct StrengthView: View {
    @Environment(Account.self) var account
    @State private var exercise = ""
    @State private var weight = ""
    @State private var reps = ""
    @State private var editing = false
    @State private var work = Work()
    var body: some View {
        Remote([Strength].self,"strength") { values in
            Page {
                Text("每次练完，自动更新本次最佳组。").hint()
                Button("添加力量数据") { edit(nil) }.buttonStyle(ActionStyle())
                ForEach(values, id:\.exercise) { item in
                    VStack(alignment:.leading,spacing:10) {
                        Button { edit(item) } label: {
                            DetailRow(item.exercise,"\(number(item.weight)) kg × \(item.reps) 次 · \(item.date ?? "")")
                        }
                        if let rm = item.estimated_1rm, let best = item.best_1rm {
                            Text("估算 1RM \(number(rm)) kg · 最佳 \(number(best)) kg").hint()
                        }
                        if let sets = item.last_sets, !sets.isEmpty {
                            Text("上次训练  " + (item.last_session_date ?? "")).font(.subheadline.bold())
                            Text(sets.map { $0.summary(unit:"次") }.joined(separator:"\n")).hint()
                        }
                        if let target = item.next_target {
                            Text("下次目标  \(number(target.weight)) kg").foregroundStyle(Color.action)
                            Text(target.rule_text ?? "").hint()
                        }
                        ConfirmAction(title:"删除力量数据",message:"移除「\(item.exercise)」的力量记录，保留已完成训练。") {
                            work.run {
                                _ = try await account.api.fetch([Strength].self,"strength",method:"DELETE",query:["exercise":item.exercise])
                                account.refresh()
                            }
                        }
                    }.tile()
                }
            }
        }.screen("力量数据").handling(work)
            .sheet(isPresented:$editing) {
                Page {
                    Text("力量数据").font(.title2.bold())
                    EntryField("动作名称",$exercise)
                    EntryField("负重 kg · 自重填 0",$weight,numeric:true)
                    EntryField("次数",$reps,numeric:true)
                    Button("保存") {
                        work.run {
                            guard !exercise.clean.isEmpty, let w = weight.decimalValue, w >= 0, let count = Int(reps), count > 0
                            else { throw Problem("请核对动作名称、负重和次数") }
                            let request = StrengthRequest(exercise:exercise.clean,weight:w,reps:count)
                            _ = try await account.api.fetch([Strength].self,"strength",method:"PUT",body:request)
                            editing = false
                            account.refresh()
                        }
                    }.buttonStyle(ActionStyle())
                }.handling(work)
            }
    }
    func edit(_ item: Strength?) {
        exercise = item?.exercise ?? ""
        weight = item.map { number($0.weight) } ?? ""
        reps = item.map { String($0.reps) } ?? ""
        editing = true
    }
}

struct EquipmentView: View {
    @Environment(Account.self) var account
    @State private var catalog: Equipment?
    @State private var selected = Set<String>()
    @State private var note = ""
    @State private var original = ""
    @State private var work = Work()
    @State private var review = false
    var body: some View {
        Page {
            if let catalog {
                Text("已选 \(selected.count) 件器材").font(.title3.bold())
                ScrollView(.horizontal,showsIndicators:false) {
                    HStack {
                        ForEach(catalog.presets,id:\.name) { preset in
                            Button(preset.name) { selected = Set(preset.ids) }.buttonStyle(.bordered)
                        }
                        Button("清空选择") { selected.removeAll() }
                    }
                }
                ForEach(catalog.categories,id:\.name) { group in
                    Text(group.name).font(.headline)
                    LazyVGrid(columns:[GridItem(.adaptive(minimum:100))]) {
                        ForEach(group.items) { item in
                            let picked = selected.contains(item.id)
                            Button {
                                if picked { selected.remove(item.id) } else { selected.insert(item.id) }
                            } label: {
                                VStack(spacing:6) {
                                    GearArt(id:item.id)
                                    Text(item.name).font(.caption.bold()).lineLimit(2).frame(minHeight:32)
                                    Image(systemName:picked ? "checkmark.circle.fill" : "circle")
                                }.padding(8).frame(maxWidth:.infinity)
                                    .background(picked ? Color.soft : .card,in:RoundedRectangle(cornerRadius:14))
                                    .foregroundStyle(picked ? Color.action : .ink)
                            }
                        }
                    }
                }
                EntryField("补充说明",$note)
                Button("按现在的器材重看周计划") { save(reassess:true) }.buttonStyle(ActionStyle(strong:false))
            } else { Button("重新加载") { load() } }
        }.screen("可用器材").handling(work)
            .safeAreaInset(edge:.bottom) {
                if let catalog, Set(catalog.selected) != selected || note.clean != original {
                    Button("保存当前器材") { save(reassess:false) }.buttonStyle(ActionStyle()).padding().background(Color.paper)
                }
            }
            .task { if catalog == nil { load() } }
            .navigationDestination(isPresented:$review) { ReviewView() }
    }
    func load() {
        work.run {
            let data = try await account.api.fetch(Equipment.self,"equipment")
            let profile = try await account.api.profile()
            note = profile["equipment"] ?? ""
            original = note
            catalog = data
            selected = Set(data.selected)
        }
    }
    func save(reassess: Bool) {
        work.run {
            if Set(catalog?.selected ?? []) != selected {
                catalog = try await account.api.fetch(Equipment.self,"equipment",method:"PUT",body:["ids":selected.sorted()])
                account.refresh()
            }
            if note.clean != original {
                _ = try await account.api.profile(["equipment":note.clean])
                original = note.clean
                account.refresh()
            }
            if reassess {
                _ = try await account.api.fetch(ReviewState.self,"coach/review",method:"POST")
                review = true
            } else { work.notice = "已保存器材" }
        }
    }
}

struct Settings: View {
    @Environment(Account.self) var account
    @Environment(Login.self) var login
    @Environment(\.openURL) var openURL
    @State private var server = ""
    @State private var token = ""
    @State private var work = Work()
    @AppStorage("liveTimer") private var liveTimer = true
    @AppStorage("appearance") private var appearance = "system"
    var body: some View {
        Page {
            Text("账号与服务器").font(.headline)
            EntryField("服务器地址",$server).literal()
            SecureField("原服务器可留空沿用口令",text:$token).field().literal()
            HStack {
                Button("测试连接") { test(false) }.buttonStyle(ActionStyle(strong:false))
                Button("验证并保存") { test(true) }.buttonStyle(ActionStyle())
            }
            Button("复制我的访问口令") { account.copyToken(); work.notice = "口令已复制，90 秒后自动移除" }
            NavigationLink("AI 教练 · 个人 API 设置") { AISettings() }
            NavigationLink("查看入门指南") { QuickStart(first:false) }
            ConfirmAction(title:"退出账号",message:"请确认已单独保存原口令。退出会清除本机登录和训练计时，保留服务器记录。重新加入会创建新账号。") {
                work.run { try login.logout() }
            }
            Divider()
            Text("训练计时").font(.headline)
            Toggle("锁屏与灵动岛实时活动",isOn:$liveTimer).onChange(of:liveTimer) { _, _ in account.timer.arm() }
            #if os(iOS)
            Button("检查通知权限") {
                work.run {
                    let center = UNUserNotificationCenter.current()
                    if try await center.requestAuthorization(options:[.alert,.sound]) { work.notice = "已允许通知" }
                    else if let url = URL(string:UIApplication.openSettingsURLString) { openURL(url) }
                }
            }
            #endif
            Text("外观").font(.headline)
            Picker("外观",selection:$appearance) {
                Text("跟随系统").tag("system")
                Text("日间").tag("light")
                Text("夜间").tag("dark")
            }.pickerStyle(.segmented)
            NavigationLink { ManageData() } label: { DetailRow("数据管理","按类别删除数据",icon:"trash").tile() }
            Text("Evolve   \(Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? "")").hint()
            Text("动作资料来自 free-exercise-db 与 exercises-dataset，人体轮廓来自 MuscleMap。").hint()
            DisclosureGroup("MuscleMap 许可") {
                if let url = Bundle.main.url(forResource:"body_paths_LICENSE",withExtension:"txt"),
                   let text = try? String(contentsOf:url,encoding:.utf8) { Text(text).hint() }
            }
        }.screen("设置").onAppear { server = account.credentials.server.absoluteString }.handling(work)
    }
    func test(_ save: Bool) {
        work.run {
            let url = try Credentials.endpoint(server)
            let same = url == account.credentials.server
            guard same || !token.clean.isEmpty else { throw Problem("更换服务器时，请填写对应的访问口令") }
            let value = token.clean.isEmpty ? account.credentials.token : token.clean
            guard !value.contains(where:\.isWhitespace) else { throw Problem("请检查访问口令") }
            let api = API(url,token:value)
            defer { api.invalidate() }
            _ = try await api.profile()
            guard login.account === account else { return }
            if save && (!same || value != account.credentials.token) {
                try login.accept(Credentials(server:url, token:value, guide:false, scope:UUID()))
                account.api.invalidate()
                account.timer.stop()
                try? Vault.remove(account.stepKey)
            } else { work.notice = save ? "已保存" : "连接成功" }
        }
    }
}

struct ManageData: View {
    @Environment(Account.self) var account
    @State private var work = Work()
    @State private var confirmation = ""
    let options = [("sessions","所有训练、组记录和训练对话"),("meals","所有饮食记录"),("chat","所有教练对话"),
                   ("plans","训练规划和饮食计划"),("strength","所有力量数据"),("profile","身体资料、体重和器材"),
                   ("all","全部数据，包括签到、称号、头像和 AI 配置")]
    var body: some View {
        Page {
            Text("删除会同步到同一账号的其他设备，无法撤销。单条记录请在统计或饮食页操作。").hint()
            ForEach(options.indices,id:\.self) { i in
                let item = options[i]
                if item.0 == "all" {
                    Divider()
                    EntryField("全部重置前请输入「全部重置」",$confirmation)
                }
                ConfirmAction(title:"删除" + item.1, message:"确定永久删除当前账号的\(item.1)？") {
                    work.run {
                        try await account.api.delete("data/" + item.0)
                        if ["all","sessions"].contains(item.0) { account.timer.stop() }
                        if ["all","meals"].contains(item.0) { try account.forgetMeal() }
                        if ["all","sessions","chat"].contains(item.0) { account.clearDrafts() }
                        confirmation = ""
                        account.refresh()
                        work.notice = "删除完成"
                    }
                }.disabled(item.0 == "all" && confirmation != "全部重置").tile()
            }
        }.screen("数据管理").handling(work)
    }
}
