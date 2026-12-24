import SwiftUI
import Charts

struct Period: View {
    @Binding var period: String
    @Binding var offset: Int
    var ranking = false
    var body: some View {
        HStack(spacing:14) {
            Button { offset -= 1 } label: { Image(systemName:"chevron.left").frame(width:28,height:36) }
                .accessibilityLabel("上一期")
            Picker("周期",selection:$period) {
                Text(ranking ? "日榜" : "日").tag("day")
                Text(ranking ? "周榜" : "周").tag("week")
                Text(ranking ? "月榜" : "月").tag("month")
                if !ranking { Text("年").tag("year") }
            }.pickerStyle(.segmented).onChange(of:period) { _,_ in offset = 0 }
            Button { offset += 1 } label: { Image(systemName:"chevron.right").frame(width:28,height:36) }
                .accessibilityLabel("下一期").disabled(offset >= 0)
        }
    }
}
struct StatsView: View {
    @State private var diet = false
    @State private var period = "week"
    @State private var offset = 0
    var query: [String:String] { ["period":period,"offset":String(offset)] }
    var body: some View {
        VStack(spacing:8) {
            HStack {
                Picker("统计", selection:$diet) { Text("训练").tag(false); Text("饮食").tag(true) }.pickerStyle(.segmented)
                NavigationLink { RankingView() } label: { Label("榜单",systemImage:"trophy") }
            }.padding(.horizontal,20)
            Period(period:$period,offset:$offset).padding(.horizontal,20)
            if diet {
                Remote(DietStats.self,"stats/diet",query:query) { value in DietOverview(value:value) }
            } else {
                Remote(TrainingStats.self,"stats",query:query) { value in TrainingOverview(value:value,period:period) }
            }
        }.background(Color.paper.ignoresSafeArea())
    }
}

struct Bars: View {
    let labels: [String]
    let values: [Double]
    let unit: String
    let current: Int?
    @State private var selected: String?
    var body: some View {
        VStack(alignment:.leading) {
            if let selected, let i = labels.firstIndex(of:selected),values.indices.contains(i) {
                Text("\(selected)  ·  \(number(values[i])) \(unit)").font(.subheadline.bold())
            } else { Text("点柱子查看数值").hint() }
            Chart(Array(values.enumerated()), id:\.offset) { i, value in
                BarMark(x:.value("日期",labels[i]),y:.value("数值",value))
                    .foregroundStyle(labels[i] == selected || (selected == nil && i == current) ? Color.brand : Color.greens[3])
                    .cornerRadius(4)
            }.chartXSelection(value:$selected).frame(height:172)
                .chartXAxis {
                    AxisMarks(values:labels.enumerated().compactMap { $0.offset.isMultiple(of: max(1,labels.count/6)) ? $0.element : nil }) {
                        AxisValueLabel()
                    }
                }
        }
    }
}
struct TrainingOverview: View {
    let value: TrainingStats
    let period: String
    @State private var metric = 0
    var body: some View {
        Page {
            HStack {
                VStack(alignment:.leading) { Text(value.title).font(.title.bold()); Text(value.subtitle).hint() }
                Spacer()
                NavigationLink("训练报告") { Reports() }
            }
            let total = value.totals
            VStack(spacing:16) {
                HStack {
                    Metric("训练次数","\(total.sessions) 次")
                    Metric("训练时长","\(total.minutes) 分钟")
                    Metric("记录组数","\(total.sets) 组")
                }
                HStack {
                    Metric("训练容量",number(total.volume) + " kg")
                    Metric("消耗热量",number(total.calories) + " kcal")
                }
                Picker("指标",selection:$metric) {
                    Text("训练容量").tag(0); Text("消耗热量").tag(1); Text("时长").tag(2)
                }.pickerStyle(.segmented)
                Bars(labels:value.buckets.map { $0.label ?? "" },
                     values:value.buckets.map { metric == 0 ? $0.volume : metric == 1 ? $0.calories : Double($0.minutes) },
                     unit:["kg","kcal","分钟"][metric],current:value.current_index)
                if metric == 1 { Text("训练消耗为 AI 估算值。").hint() }
            }.tile()
            Text("肌群训练量").font(.title3.bold())
            VStack(alignment:.leading,spacing:14) {
                let avg = period == "month" || period == "year"
                Text(avg ? "按每周平均组数" : "按本期组数").hint()
                BodyMap(bodyType:value.body ?? "male",muscles:value.muscles,weeklyAverage:avg,day:period == "day")
                ForEach(value.muscles,id:\.name) { muscle in
                    HStack {
                        Text(muscle.name).frame(width:66,alignment:.leading)
                        let count = avg ? muscle.weekly_sets : muscle.sets
                        ProgressView(value:min(1,count/(period == "day" ? 10 : 15))).tint(Color.greens[3])
                        Text(number(count) + " 组").monospacedDigit()
                    }.font(.subheadline)
                }
            }.tile()
            Text("近一年打卡").font(.title3.bold())
            Remote(ActivitySummary.self,"stats/activity") { activity in HeatMap(value:activity) }.frame(minHeight:180)
            Text("训练记录").font(.title3.bold())
            if value.sessions.isEmpty { Text("这段时间没有训练记录。").hint() }
            ForEach(value.sessions) { session in
                NavigationLink { SessionView(id:session.id) } label: {
                    let detail = "\(session.date) · \(session.minutes ?? 0) 分钟 · \(number(session.volume)) kg"
                    DetailRow(session.title + (session.active ? " · 进行中" : ""), detail).tile()
                }
            }
        }
    }
}
struct HeatMap: View {
    let value: ActivitySummary
    @State private var selection: String?
    var body: some View {
        let byDate = Dictionary(value.days.map { ($0.date,$0) }, uniquingKeysWith: { a,_ in a })
        let first = LocalDay.parse(value.start) ?? Date()
        let last = LocalDay.parse(value.end) ?? Date()
        let count = (LocalDay.calendar.dateComponents([.day],from:first,to:last).day ?? 0) + 1
        VStack(alignment:.leading,spacing:12) {
            Text("训练 \(value.trained_days) 天 · 连续 \(value.streak_weeks) 周").font(.headline)
            ScrollView(.horizontal,showsIndicators:false) {
                LazyHGrid(rows:Array(repeating:GridItem(.fixed(13),spacing:3),count:7),spacing:3) {
                    ForEach(0..<max(0,count),id:\.self) { i in
                        let key = LocalDay.key(LocalDay.calendar.date(byAdding:.day,value:i,to:first) ?? first)
                        let level = byDate[key]?.level ?? 0
                        Button { selection = key } label: {
                            RoundedRectangle(cornerRadius:3).fill(Color.greens[min(4,max(0,level))]).frame(width:13,height:13)
                                .overlay { if selection == key { RoundedRectangle(cornerRadius:3).stroke(Color.brand,lineWidth:2) } }
                        }.accessibilityLabel(key + (level > 0 ? " 有训练" : " 未训练"))
                    }
                }
            }.defaultScrollAnchor(.trailing)
            if let key = selection {
                if let date = byDate[key] {
                    Text("\(key) · \(date.minutes) 分钟 · \(date.sets) 组 · \(number(date.volume)) kg").hint()
                    ForEach(Array(date.session_ids.enumerated()), id:\.element) { i,id in
                        NavigationLink("查看第 \(i+1) 场训练") { SessionView(id:id) }
                    }
                } else { Text(key + " · 没有训练记录").hint() }
            } else {
                HStack {
                    Text("少")
                    ForEach(0..<5,id:\.self) { i in Color.greens[i].frame(width:12,height:12).clipShape(RoundedRectangle(cornerRadius:3)) }
                    Text("多")
                }.font(.caption)
            }
        }.tile()
    }
}
struct DietOverview: View {
    let value: DietStats
    @State private var metric = 0
    var body: some View {
        let t = value.totals
        let days = Double(max(1,t.days))
        Page {
            Text(value.title).font(.title.bold())
            Text(value.subtitle + " · 已记录 \(t.days) / \(t.elapsed_days ?? 0) 天").hint()
            VStack(alignment:.leading,spacing:16) {
                HStack {
                    Metric("日均摄入",number(t.calories/days) + " kcal")
                    Metric("日均热量缺口",t.gap.map { number($0/days) + " kcal" } ?? "—")
                }
                HStack {
                    Metric("蛋白质",number(t.protein_g/days)+" g")
                    Metric("碳水",number(t.carbs_g/days)+" g")
                    Metric("脂肪",number(t.fat_g/days)+" g")
                }
                if let target = value.plan?.calories { Text("计划每天 \(number(target)) kcal").hint() }
                Picker("指标",selection:$metric) {
                    Text("摄入").tag(0); Text("热量缺口").tag(1); Text("训练消耗").tag(2)
                }.pickerStyle(.segmented)
                if metric == 1 && t.gap == nil {
                    Text("补齐身体资料后可估算热量缺口。").hint()
                } else {
                    Bars(labels:value.buckets.map { $0.label ?? "" },
                         values:value.buckets.map { metric == 0 ? $0.calories : (metric == 1 ? ($0.gap ?? 0) : $0.burned) },
                         unit:"kcal",current:value.current_index)
                }
                Text("仅统计记过餐的日期。热量缺口 = 日常消耗 + 训练消耗 − 摄入。").hint()
            }.tile()
            Text("基础代谢").font(.headline)
            if let base = value.bmr.value {
                Text("\(number(base)) kcal · 日常消耗 \(number(value.bmr.daily ?? base)) kcal")
                Text(value.bmr.method ?? "").hint()
            } else {
                NavigationLink("补充" + (value.bmr.missing ?? []).joined(separator:"、")) { ProfileEditor() }
            }
            ForEach(value.meals) { meal in MealRow(meal:meal).tile() }
            ForEach(value.days,id:\.date) { item in
                NavigationLink { DietView(day:LocalDay.parse(item.date) ?? Date(),followsToday:false) } label: {
                    let gap = item.gap.map { " · 缺口 \(number($0))" } ?? ""
                    DetailRow("\(item.date) · \(item.meals) 餐","摄入 \(number(item.calories)) kcal"+gap).tile()
                }
            }
        }
    }
}

struct RankingView: View {
    @State private var period = "week"
    @State private var offset = 0
    var body: some View {
        VStack {
            Period(period:$period,offset:$offset,ranking:true).padding(.horizontal)
            Remote(Ranking.self,"leaderboard",query:["period":period,"offset":String(offset)]) { result in
                Page {
                    Text(result.title).font(.title.bold())
                    Text(result.subtitle + " · " + result.timezone).hint()
                    if let rank = result.my_rank, result.trained.contains(where:\.is_me) {
                        let delta = result.previous_rank.map { $0-rank }
                        let change = delta.map { $0 == 0 ? "持平" : $0 > 0 ? "↑ \($0)" : "↓ \(-$0)" } ?? "上期无排名"
                        Text("我的排名  \(rank)    " + change).bold().tile(.soft)
                    }
                    if result.trained.isEmpty { Text("本期还没有训练记录").hint() }
                    if !result.podium.isEmpty { podium(result.podium) }
                    ForEach(Array(result.trained.enumerated()),id:\.offset) { i,entry in
                        row(entry, entries:result.trained)
                    }
                    let inactive = result.entries.filter { $0.sets == 0 }
                    if !inactive.isEmpty {
                        DisclosureGroup("本期未训练 · \(inactive.count) 人") {
                            ForEach(Array(inactive.enumerated()),id:\.offset) { _,entry in row(entry,entries:[]) }
                        }
                    }
                    Text("训练容量按每组重量 × 次数累加。同容量并列，自重和计时不折算重量。日榜只列出记过组的成员。").hint()
                }
            }
        }.screen("训练榜单")
    }
    func podium(_ leaders: [Ranking.Entry]) -> some View {
        HStack(alignment:.bottom,spacing:6) {
            ForEach([2,1,3],id:\.self) { rank in
                if let item = leaders.first(where:{ $0.rank == rank }) {
                    VStack(spacing:6) {
                        Avatar(id:item.avatar_id ?? "",size:rank == 1 ? 60 : 45)
                        Text(item.name).font(.subheadline.bold()).lineLimit(1)
                        Text(number(item.volume)+" kg").font(.caption).lineLimit(1).minimumScaleFactor(0.65)
                        Text("\(rank)").font(.title.bold()).frame(maxWidth:.infinity).frame(height:CGFloat(94 - rank*18))
                            .background(rank == 1 ? Color.soft : .well,in:RoundedRectangle(cornerRadius:12))
                    }
                }
            }
        }
    }
    func row(_ entry: Ranking.Entry, entries: [Ranking.Entry]) -> some View {
        DisclosureGroup {
            Text("\(entry.sessions) 场训练 · \(entry.sets) 组").hint()
            if let higher = entries.last(where: { $0.rank < entry.rank }) {
                Text("距前一名差 \(number(higher.volume-entry.volume)) kg").hint()
            }
            if let lower = entries.first(where: { $0.rank > entry.rank }) {
                Text("领先后一名 \(number(entry.volume-lower.volume)) kg").hint()
            }
        } label: {
            HStack {
                if entry.sets > 0 {
                    Text("\(entry.rank)").bold().foregroundStyle(entry.rank <= 3 && entry.volume > 0 ? Color.action : .muted)
                }
                Avatar(id:entry.avatar_id ?? "",size:40)
                VStack(alignment:.leading) {
                    Text(entry.name + (entry.is_me ? " · 我" : "")).font(.subheadline.bold()).lineLimit(1)
                    if let name = entry.title { Badge(name:name,id:entry.title_id ?? "") }
                }
                Spacer()
                Text(number(entry.volume)+" kg").font(.subheadline.bold()).monospacedDigit()
            }
        }.tile(entry.is_me ? .soft : .card)
    }
}
