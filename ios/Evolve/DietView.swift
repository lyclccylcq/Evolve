import SwiftUI

private let nutrientLabels = ["热量 kcal", "蛋白质 g", "碳水 g", "脂肪 g"]
private let meals = ["早餐","午餐","晚餐","加餐"]

struct DietView: View {
    @State var day = Date()
    @State var followsToday = true
    @Environment(\.scenePhase) var phase
    @Environment(Account.self) var account
    @State private var work = Work()
    var body: some View {
        VStack {
            HStack {
                Text("饮食").font(.largeTitle.bold())
                Spacer()
                Button("今天") { day = Date(); followsToday = true }
                DatePicker("日期", selection: $day, displayedComponents: .date).labelsHidden()
            }.padding(.horizontal,20)
            Remote(Diet.self, "diet", query: ["date":LocalDay.key(day)]) { diet in
                Page {
                    totals(diet)
                    if let saved = account.pendingMeal {
                        VStack(alignment: .leading, spacing: 10) {
                            Text("待核对 · \(saved.date) \(saved.meal)").font(.headline)
                            Text(saved.description + " · " + number(saved.calories) + " kcal")
                            Button("重试同一条记录") {
                                work.run {
                                    try await account.confirmMeal(saved)
                                    day = LocalDay.parse(saved.date) ?? day
                                }
                            }.buttonStyle(ActionStyle())
                            ConfirmAction(title:"已核对，清除本机草稿",message:"服务器上已保存的饮食记录会保留。") {
                                work.run { try account.forgetMeal() }
                            }
                        }.disabled(account.sendingMeal).tile()
                    }
                    HStack {
                        NavigationLink { MealEditor(day: day, photo: true) } label: {
                            Label("拍照估算", systemImage: "camera")
                        }.buttonStyle(ActionStyle(strong: false))
                        NavigationLink { MealEditor(day: day, photo: false) } label: {
                            Label("记一餐", systemImage: "plus")
                        }.buttonStyle(ActionStyle())
                    }.disabled(account.pendingMeal != nil)
                    Text("已记录").font(.title3.bold())
                    if diet.meals.isEmpty { Text("还没有记录").hint().tile() }
                    ForEach(diet.meals) { meal in
                        VStack(alignment: .leading, spacing: 8) {
                            MealRow(meal: meal)
                            ConfirmAction(title: "删除这条记录", message: meal.description) {
                                work.run {
                                    try await account.api.delete("meals/\(meal.id)")
                                    account.refresh()
                                }
                            }.font(.caption)
                        }.tile()
                    }
                    if let plan = diet.plan {
                        Text("饮食计划").font(.title3.bold())
                        ForEach(Array((plan.meals ?? []).enumerated()), id: \.offset) { _, meal in
                            VStack(alignment: .leading, spacing: 6) {
                                Text([meal.name,meal.time,meal.calories.map { number($0) + " kcal" }].compactMap { $0 }.joined(separator: " · ")).bold()
                                Text(meal.foods ?? "").hint()
                            }.tile()
                        }
                        Text(plan.notes ?? "").hint()
                    } else {
                        Button("和教练制定饮食计划") { account.section = 2 }
                    }
                }
            }
        }.background(Color.paper).handling(work)
            .onChange(of: day) { _, next in followsToday = LocalDay.key(next) == LocalDay.key(Date()) }
            .onChange(of: phase) { _, next in if next == .active && followsToday { day = Date() } }
    }
    func totals(_ diet: Diet) -> some View {
        let t = diet.totals
        let p = diet.plan
        return VStack(alignment: .leading, spacing: 15) {
            HStack(alignment: .firstTextBaseline) {
                Text(number(t.calories ?? 0)).font(.system(size: 40, weight: .bold, design: .rounded))
                Text((p?.calories.map { "/ " + number($0) } ?? "") + " kcal").hint()
            }
            macro("热量", t.calories, p?.calories, .brand, "kcal")
            macro("蛋白质", t.protein_g, p?.protein_g, .action)
            macro("碳水", t.carbs_g, p?.carbs_g, .pair(0x8B642A,0xD7B56B))
            macro("脂肪", t.fat_g, p?.fat_g, .pair(0x49684F,0x9AB78B))
        }.tile()
    }
    func macro(_ name: String, _ current: Double?, _ target: Double?, _ color: Color, _ unit: String = "g") -> some View {
        VStack(spacing: 5) {
            HStack {
                Text(name)
                Spacer()
                Text(number(current ?? 0) + (target.map { " / " + number($0) } ?? "") + " " + unit).monospacedDigit()
            }.font(.subheadline)
            if let target, target > 0 { ProgressView(value: min(current ?? 0,target), total: target).tint(color) }
        }
    }
}
struct MealRow: View {
    let meal: Meal
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack { Text(meal.meal).bold(); Spacer(); Text(number(meal.calories) + " kcal").bold() }
            Text(meal.description)
            Text(meal.macros).hint()
        }
    }
}

struct MealEditor: View {
    @State var day: Date
    let photo: Bool
    @Environment(Account.self) var account
    @Environment(\.dismiss) var dismiss
    @State private var meal = ""
    @State private var description = ""
    @State private var numbers = ["","","",""]
    @State private var image: Data?
    @State private var notes = ""
    @State private var foods: [Food] = []
    @State private var editing: Int?
    @State private var work = Work()
    private var pending: MealRequest? { account.pendingMeal }
    var body: some View {
        Page {
            Group {
                DatePicker("日期", selection: $day, displayedComponents: .date)
                Picker("餐次", selection: $meal) {
                    ForEach(meals, id: \.self) { Text($0) }
                }.pickerStyle(.segmented)
                if photo { photoFields }
                else {
                    EntryField("吃了什么", $description)
                    ForEach(0..<4, id: \.self) { i in EntryField(nutrientLabels[i], $numbers[i], numeric: true) }
                }
            }.disabled(pending != nil)
            if pending != nil { Text("保存结果待核对，重试沿用原来的记录编号。").hint() }
            Button(pending == nil ? "确认记餐" : "重试同一条记录") { submit() }.buttonStyle(ActionStyle())
                .disabled(photo && foods.isEmpty)
        }.screen(photo ? "拍照估算" : "记一餐").handling(work)
            .task {
                if meal.isEmpty {
                    let hour = LocalDay.calendar.component(.hour, from: Date())
                    meal = meals[hour < 10 ? 0 : hour < 15 ? 1 : hour < 21 ? 2 : 3]
                }
            }
            .sheet(isPresented: Binding(get: { editing != nil }, set: { if !$0 { editing = nil } })) {
                if let i = editing {
                    FoodEditor(food: foods.indices.contains(i) ? foods[i] : Food()) { value in
                        if foods.indices.contains(i) { foods[i] = value } else { foods.append(value) }
                        editing = nil
                    }
                }
            }
    }
    @ViewBuilder var photoFields: some View {
        PhotoInput(data: $image)
            .onChange(of: image) { _, _ in foods = []; notes = "" }
        EntryField("补充份量、用油或做法（可选）", $description)
        Text("点估算后照片会发送给配置的 AI 服务。先核对份量和营养，再确认记餐。").hint()
        Button("估算照片") {
            work.run {
                guard let image else { throw Problem("请先拍照或选一张照片") }
                let response = try await account.api.fetch(Estimate.self, "diet/photo/estimate", method: "POST",
                    body: ["message":description.clean, "image_base64":image.base64EncodedString()])
                guard response.estimated && response.foods.allSatisfy(\.valid) else { throw Problem("请重新拍照或手动填写") }
                notes = response.notes ?? ""
                foods = response.foods
            }
        }.buttonStyle(ActionStyle(strong: false)).disabled(image == nil)
        if !notes.isEmpty { Text(notes).hint() }
        ForEach(Array(foods.enumerated()), id: \.offset) { i, food in
            VStack(alignment: .leading, spacing: 8) {
                Button { editing = i } label: {
                    DetailRow(food.name, "\(number(food.grams)) g · \(number(food.calories_per_100g * food.grams / 100)) kcal")
                }
                HStack {
                    Button("半份") { foods[i].grams = max(0.1, food.grams / 2) }
                    Button("双份") { foods[i].grams = min(5000, food.grams * 2) }
                    Spacer()
                    Button("移除", role: .destructive) { foods.remove(at: i) }
                }
            }.tile()
        }
        Button("添加食物") { editing = -1 }.disabled(foods.count >= 12)
        if let values = try? Food.totals(foods) {
            Text("合计  \(number(values[0])) kcal").font(.title2.bold())
            Text("蛋白质 \(number(values[1])) · 碳水 \(number(values[2])) · 脂肪 \(number(values[3])) g").hint()
        }
    }
    func submit() {
        work.run {
            let request: MealRequest
            if let pending { request = pending }
            else {
                let values = try photo ? Food.totals(foods) : numbers.map { $0.clean.isEmpty ? 0 : $0.decimalValue ?? -1 }
                let caption = foods.map { $0.name + " " + number($0.grams) + "g" }.joined(separator: "、") + "（照片估算）"
                request = try MealRequest(key: UUID().uuidString, date: LocalDay.key(day), meal: meal,
                                          description: photo ? caption : description, values: values)
            }
            try await account.confirmMeal(request)
            dismiss()
        }
    }
}

struct FoodEditor: View {
    let food: Food
    let saved: (Food) -> Void
    @State private var name = ""
    @State private var grams = ""
    @State private var values = ["","","",""]
    @State private var work = Work()
    var body: some View {
        Page {
            Text("调整食物").font(.title2.bold())
            EntryField("食物名称", $name)
            EntryField("实际份量 g", $grams, numeric: true)
            Text("每 100 g 营养").font(.headline)
            ForEach(0..<4, id: \.self) { i in EntryField(nutrientLabels[i], $values[i], numeric: true) }
            Button("完成") {
                let n = values.map { $0.decimalValue ?? -1 }
                let value = Food(name: name.clean, grams: grams.decimalValue ?? 0, calories_per_100g: n[0],
                                 protein_per_100g: n[1], carbs_per_100g: n[2], fat_per_100g: n[3])
                if value.valid { saved(value) } else { work.notice = "请核对食物名称、份量和每 100 g 的营养值" }
            }.buttonStyle(ActionStyle())
        }.onAppear {
            name = food.name
            grams = number(food.grams)
            values = food.nutrients.map(number)
        }.handling(work)
    }
}
