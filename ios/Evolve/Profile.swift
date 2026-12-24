import SwiftUI

struct Avatar: View {
    static let ids = ["tabby","panda","rabbit","shiba","wolf","frog","red_panda","black_cat","bear"]
    static let labels = ["橘猫","熊猫","白兔","柴犬","灰狼","青蛙","小熊猫","黑猫","棕熊"]
    #if os(iOS)
    static let tiles: [CGImage] = {
        guard let sheet = UIImage(named: "pixel_avatars")?.cgImage else { return [] }
        let side = sheet.width / 3
        return (0..<9).compactMap { i in
            sheet.cropping(to: CGRect(x: i % 3 * side, y: i / 3 * side, width: side, height: side))
        }
    }()
    #endif
    let id: String
    var size: CGFloat = 54
    var body: some View {
        let i = Self.ids.firstIndex(of: id) ?? 0
        Group {
            #if os(iOS)
            if Self.tiles.indices.contains(i) {
                Image(decorative:Self.tiles[i],scale:1).resizable().interpolation(.none)
            } else { Image(systemName:"person.fill") }
            #else
            Color.well
            #endif
        }.frame(width:size,height:size).clipShape(RoundedRectangle(cornerRadius:size/4))
            .accessibilityLabel(Self.labels[i])
    }
}

struct Badge: View {
    let name: String
    let id: String
    var body: some View {
        let palette: [Color] = [.pair(0x4E5F64,0xC1CED0),.pair(0x166347,0x79DDB3),.pair(0x185892,0x87C8FF),
                                .pair(0x61399B,0xCFB0FF),.pair(0x794B00,0xFFD15B),.pair(0x9F2851,0xFF94B2)]
        let (level,mark) = style
        let tone = level == 6 ? Color.pair(0x066363,0x7CDED5) : palette[level]
        HStack(spacing:5) {
            Canvas { context,_ in
                for (y,row) in (Artwork.shared?.badges[mark] ?? []).enumerated() {
                    for (x,c) in row.enumerated() where c != "." {
                        context.opacity = c == "+" ? 0.45 : 1
                        context.fill(Path(CGRect(x:x*2,y:y*2,width:2,height:2)),with:.color(tone))
                    }
                }
            }.frame(width:24,height:24)
            Text(name).font(.caption.bold()).foregroundStyle(tone)
        }.padding(.horizontal,8).padding(.vertical,3).background(tone.opacity(0.12), in: Capsule())
    }
    var style: (Int,String) {
        if id.hasPrefix("bmi_") { return (6,"HEART") }
        if let index = ["first","spark","regular","orbit","century"].firstIndex(of:id) { return (index,"FIRE") }
        if let index = ["weight_1t","weight_5t","weight_10t","weight_50t","weight_100t","weight_500t","weight_1000t"].firstIndex(of:id) {
            return (min(5,index),"BAR")
        }
        let key = String(id.prefix(while: { $0 != "_" }))
        let mark = ["back":"WINGS","upper":"FLEX","lower":"SHOE","core":"SHIELD"][key] ?? "SEED"
        return ([1,20,80,200,500].firstIndex(of:id.firstNumber ?? 1) ?? 0, mark)
    }
}

struct MyPage: View {
    @Environment(Account.self) var account
    @State private var work = Work()
    @State private var editing = false
    @State private var name = ""
    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("我的").font(.largeTitle.bold())
                Spacer()
                NavigationLink { Settings() } label: { Label("设置", systemImage:"gearshape") }
            }.padding(.horizontal, 20).padding(.top, 14)
            Remote(Personal.self,"personal") { value in
                profile(value)
            }
        }.background(Color.paper).alert("修改用户名", isPresented:$editing) {
            TextField("最多 20 个字",text:$name)
            Button("取消",role:.cancel) {}
            Button("保存") {
                work.run {
                    guard (1...20).contains(name.clean.count) else { throw Problem("用户名应为 1 到 20 个字") }
                    _ = try await account.api.fetch(Personal.self,"personal/name",method:"PUT",body:["name":name.clean])
                    account.refresh()
                }
            }
        }.handling(work)
    }
    func profile(_ value: Personal) -> some View {
        Page {
            HStack(spacing: 14) {
                NavigationLink { Avatars() } label: { Avatar(id:value.avatar_id,size:78) }
                VStack(alignment:.leading, spacing:8) {
                    Button { name = value.name; editing = true } label: {
                        HStack { Text(value.name).font(.title2.bold()); Image(systemName:"pencil") }
                    }
                    NavigationLink { Titles() } label: { Badge(name:value.active,id:value.activeID) }
                }
            }
            checkIn(value)
            NavigationLink { Titles() } label: { DetailRow("称号馆", "累计训练重量  \(number(value.total_weight_kg)) kg", icon:"crown").tile() }
            NavigationLink { GoalView() } label: {
                DetailRow("计划模式", value.goal_plan?.summary ?? "设置计划目标与周期",icon:"scope").tile()
            }
            if let note = value.goal_plan?.reminder, !note.isEmpty { Text(note).foregroundStyle(Color.action) }
            VStack(spacing: 9) {
                NavigationLink { ProfileEditor() } label: { DetailRow("身体与训练资料",icon:"person") }
                Divider()
                NavigationLink { StrengthView() } label: { DetailRow("力量数据",icon:"dumbbell") }
                Divider()
                NavigationLink { EquipmentView() } label: { DetailRow("可用器材",icon:"figure.strengthtraining.traditional") }
                Divider()
                NavigationLink { ReviewView() } label: { DetailRow("计划复核与自动适配",icon:"arrow.triangle.2.circlepath") }
            }.tile()
        }
    }
    func checkIn(_ value: Personal) -> some View {
        VStack(spacing:14) {
            HStack {
                Text("连续 \(value.streak) 天").font(.headline)
                Spacer()
                Text("累计签到 \(value.total_days) 天").hint()
            }
            HStack {
                ForEach(0..<7,id:\.self) { i in
                    let done = value.week.indices.contains(i) && value.week[i]
                    VStack {
                        Text(LocalDay.week[i]).font(.caption)
                        Image(systemName:done ? "checkmark.circle.fill" : "circle")
                            .font(.title3).foregroundStyle(done ? Color.action : .muted)
                    }.frame(maxWidth:.infinity)
                }
            }
            Button(value.checked ? "今天已签到" : "今日签到") {
                work.run {
                    _ = try await account.api.fetch(Personal.self,"personal/check-in",method:"POST",body:[String:String]())
                    account.refresh()
                }
            }.buttonStyle(ActionStyle(strong: !value.checked)).disabled(value.checked)
        }.tile()
    }
}

struct Avatars: View {
    @Environment(Account.self) var account
    @State private var work = Work()
    var body: some View {
        Remote(Personal.self,"personal") { value in
            Page {
                LazyVGrid(columns:Array(repeating:GridItem(.flexible()),count:3),spacing:18) {
                    ForEach(Avatar.ids.indices,id:\.self) { i in
                        let id = Avatar.ids[i]
                        Button {
                            work.run {
                                _ = try await account.api.fetch(Personal.self,"personal/appearance",method:"PUT",body:["avatar_id":id])
                                account.refresh()
                            }
                        } label: {
                            VStack {
                                Avatar(id:id,size:78)
                                Text(Avatar.labels[i]).font(.caption)
                            }.padding(8).background(id == value.avatar_id ? Color.soft : .card, in:RoundedRectangle(cornerRadius:16))
                        }
                    }
                }
            }
        }.screen("选择头像").handling(work)
    }
}

struct Titles: View {
    @Environment(Account.self) var account
    @State private var work = Work()
    @State private var bmiTitle: Honor?
    var body: some View {
        Remote(Personal.self,"personal") { value in
            Page {
                Text("正在佩戴").hint()
                Badge(name:value.active,id:value.activeID)
                Button(value.auto_weight ? "已自动佩戴最高重量称号" : "自动佩戴最高重量称号") { equip("auto_weight") }
                    .disabled(value.auto_weight)
                group("签到","累计 \(value.total_days) 天",value.titles,value)
                group("训练重量","累计 \(number(value.total_weight_kg)) kg",value.weight_titles,value)
                ForEach(value.title_series) { series in
                    group(series.name,[series.metric,series.goal,series.rule].compactMap { $0 }.joined(separator:"\n"),
                          series.titles,value,privateTitle:series.id == "bmi")
                }
            }
        }.screen("称号馆").handling(work).alert(item:$bmiTitle) { title in
            Alert(title:Text("在榜单公开此称号？"), message:Text("其他成员可以看到「\(title.name)」，可能据此推测你的 BMI 区间。"),
                  primaryButton:.default(Text("确认佩戴")) { equip(title.id) },secondaryButton:.cancel(Text("取消")))
        }
    }
    func group(_ title: String, _ text: String, _ items: [Honor], _ value: Personal, privateTitle: Bool = false) -> some View {
        VStack(alignment:.leading,spacing:12) {
            Text(title).font(.title3.bold())
            Text(text).hint()
            ForEach(items) { item in
                HStack {
                    VStack(alignment:.leading) {
                        Badge(name:item.name,id:item.id)
                        Text(item.condition ?? (item.kg.map { "\($0) kg" } ?? "\(item.days ?? 0) 天")).hint()
                    }
                    Spacer()
                    if item.id == value.activeID { Text("佩戴中").hint() }
                    else if value.unlocked(item) {
                        Button("佩戴") { if privateTitle { bmiTitle = item } else { equip(item.id) } }
                    } else { Image(systemName:"lock").foregroundStyle(Color.muted) }
                }
            }
        }.tile()
    }
    func equip(_ id: String) {
        work.run {
            _ = try await account.api.fetch(Personal.self,"personal/appearance",method:"PUT",body:["title_id":id])
            account.refresh()
        }
    }
}

private let fields = [
    ("age","年龄"),("height_cm","身高 cm"),("weight_kg","体重 kg"),("body_fat_pct","体脂率 %"),
    ("resting_hr","静息心率"),("days_per_week","每周训练天数"),("session_minutes","每次训练分钟数"),
    ("goal","目标补充"),("experience","训练经验"),("injuries","伤病情况"),("notes","备注")
]
typealias Profile = [String:String]
extension Binding where Value == Profile {
    func field(_ key: String) -> Binding<String> {
        Binding<String>(get: { wrappedValue[key] ?? "" }, set: { wrappedValue[key] = $0 })
    }
}
struct ProfileEditor: View {
    @Environment(Account.self) var account
    @Environment(\.dismiss) var dismiss
    @State private var draft = Profile()
    @State private var original: Profile?
    @State private var work = Work()
    var body: some View {
        Page {
            if let original {
                Picker("性别",selection:$draft.field("sex")) {
                    Text("未填写").tag(""); Text("男").tag("男"); Text("女").tag("女")
                }.pickerStyle(.segmented)
                ForEach(fields.indices,id:\.self) { i in
                    let item = fields[i]
                    EntryField(item.1, $draft.field(item.0),numeric:i < 7)
                }
                Button("保存资料") {
                    work.run {
                        var patch = Profile()
                        for key in fields.map(\.0) + ["sex"] where draft[key,default:""].clean != original[key,default:""] {
                            patch[key] = draft[key,default:""].clean
                        }
                        if !patch.isEmpty { _ = try await account.api.profile(patch) }
                        account.refresh()
                        dismiss()
                    }
                }.buttonStyle(ActionStyle())
                NavigationLink("设置计划目标与周期") { GoalView() }
            } else { Button("加载资料") { load() } }
        }.screen("身体与训练资料").handling(work).task { if original == nil { load() } }
    }
    func load() { work.run { draft = try await account.api.profile(); original = draft } }
}

struct GoalView: View {
    @Environment(Account.self) var account
    @State private var draft = Profile()
    @State private var original: Profile?
    @State private var plan: Goal?
    @State private var work = Work()
    @State private var openCoach = false
    @State private var openReview = false
    @State private var mode = "fat_loss"
    var body: some View {
        Page {
            if let original {
                if let plan {
                    VStack(alignment:.leading,spacing:8) {
                        Text(plan.summary ?? "设置计划目标与周期").font(.title2.bold())
                        Text([plan.progress,plan.deadline.map { "截止 " + $0 },plan.note,plan.next_update.map { "下次复测 " + $0 }]
                            .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator:"\n")).hint()
                    }.tile()
                }
                EntryField("当前体重 kg",$draft.field("weight_kg"),numeric:true)
                Button("登记今天的体重") { save(["weight_kg":draft["weight_kg",default:""].clean]) }
                Picker("目标", selection:$mode) {
                    Text("减脂").tag("fat_loss")
                    Text("增强力量").tag("strength")
                }.pickerStyle(.segmented)
                EntryField("年龄",$draft.field("age"),numeric:true)
                EntryField("身高 cm",$draft.field("height_cm"),numeric:true)
                EntryField("周期 · 1 到 104 周",$draft.field("plan_weeks"),numeric:true)
                if mode == "strength" {
                    EntryField("目标动作",$draft.field("plan_exercise"))
                    EntryField("目标次数",$draft.field("plan_reps"),numeric:true)
                }
                EntryField(mode == "strength" ? "目标负重 kg" : "目标体重 kg",$draft.field("plan_target_kg"),numeric:true)
                Button("保存目标") { submit(original,false) }.buttonStyle(ActionStyle())
                if plan?.has_program == false {
                    Text("请教练制定计划会使用个人 AI 额度。").hint()
                    Button("保存并请教练制定周计划") { submit(original,true) }.buttonStyle(ActionStyle(strong:false))
                } else {
                    NavigationLink("查看计划复核与设置") { ReviewView() }
                }
                if original["plan_mode"] != nil {
                    ConfirmAction(title:"结束本阶段目标", message:"移除目标和截止日，保留训练、体重记录和已有周计划。") {
                        save(["plan_mode":""])
                    }
                }
            } else { Button("加载计划资料") { work.run { try await read() } } }
        }.screen("计划模式").handling(work)
            .task { if original == nil { work.run { try await read() } } }
            .navigationDestination(isPresented:$openCoach) { CoachView(thread:"coach") }
            .navigationDestination(isPresented:$openReview) { ReviewView() }
    }
    func read() async throws {
        let values = try await account.api.profile()
        plan = try await account.api.fetch(Personal.self,"personal").goal_plan
        mode = values["plan_mode"] ?? "fat_loss"
        draft = values
        original = values
    }
    func submit(_ original: Profile, _ coach: Bool) {
        var patch = ["plan_mode":mode, "plan_weeks":draft["plan_weeks",default:""].clean, "plan_target_kg":draft["plan_target_kg",default:""].clean]
        if mode == "strength" {
            patch["plan_exercise"] = draft["plan_exercise",default:""].clean
            patch["plan_reps"] = draft["plan_reps",default:""].clean
        }
        for key in ["age","height_cm","weight_kg"] where draft[key] != original[key] || (key == "weight_kg" && plan?.update_due == true) {
            patch[key] = draft[key,default:""].clean
        }
        save(patch,coach:coach)
    }
    func save(_ patch: Profile, coach: Bool = false) {
        work.run {
            if let weight = patch["weight_kg"], !(10...600).contains(weight.decimalValue ?? 0) { throw Problem("请核对当前体重") }
            _ = try await account.api.profile(patch)
            account.refresh()
            if coach {
                let draft = account.draft(for:"coach")
                guard draft.request == nil, !draft.sending, draft.photo == nil, draft.text.clean.isEmpty else {
                    throw Problem("目标已保存，请先核对教练中的草稿或上一条任务")
                }
                draft.text = "请根据我已保存的计划目标、身体资料、训练时间和可用器材制定一周训练计划。"
                await draft.send(to:"coach",using:account.api)
                openCoach = true
            }
            try await read()
            if !coach && plan?.review_enabled == true && plan?.has_program == true { openReview = true }
            else if !coach { work.notice = "已保存" }
        }
    }
}
