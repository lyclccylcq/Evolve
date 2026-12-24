import Foundation
import CoreGraphics

@main
struct Checks {
    static func decode<T: Decodable>(_ type: T.Type, _ s: String) throws -> T {
        try JSONDecoder().decode(type, from:Data(s.utf8))
    }
    static func require(_ flag: Bool, _ label: String) throws {
        if !flag { throw Problem(label) }
    }
    static func rejects(_ operation: () throws -> Void) throws {
        do { try operation() } catch { return }
        throw Problem("Expected rejection")
    }
    static func main() async throws {
        try await networking()
        try training()
        try nutrition()
        try coach()
        try art()
        if CommandLine.arguments.count > 1 { try snapshots(CommandLine.arguments[1]) }
        print("PASS · Authentication, requests, training, plans, timing, nutrition, tasks, privacy and vector resources")
    }
    static func networking() async throws {
        let url = try Credentials.endpoint(" demo.invalid/club/api/ ")
        try require(url.absoluteString == "https://demo.invalid/club/api/","server normalization")
        for bad in ["","https://name@host.test","https://host.test?x=1","http://host.test","https://host.test/../"] {
            try rejects { _ = try Credentials.endpoint(bad) }
        }
        let client = API(url,token:"offline")
        let key = UUID().uuidString
        let req = try client.request("chat/coach/tasks",method:"POST",query:["exercise":"肩+背"],body:Data(),key:key)
        try require(req.url?.absoluteString.contains("%2B") == true,"query encoding")
        try require(req.value(forHTTPHeaderField:"Authorization") == "Bearer offline","login header")
        try require(req.value(forHTTPHeaderField:"Request-Id") == key,"task deduplication")
        try require(req.value(forHTTPHeaderField:"X-Timezone") == TimeZone.current.identifier,"timezone")
        let join = try client.request("join",method:"POST",query:[:],body:nil,key:nil)
        try require(join.value(forHTTPHeaderField:"Authorization") == nil,"no credentials during join")
        try rejects { _ = try client.request("../other",method:"GET",query:[:],body:nil,key:nil) }
        let error = ServerError.make(HTTPURLResponse(url:url,statusCode:429,httpVersion:nil,headerFields:["Retry-After":"600"])!,body:Data())
        try require(error.retryAfter == 600,"admission cooldown")
        let profile = try decode(ProfileSnapshot.self,#"{"weight_kg":70.5,"age":"20"}"#)
        try require(profile.values["weight_kg"] == "70.5","numeric profile")
        client.invalidate()
        do {
            _ = try await client.bytes("today")
            throw Problem("logged-out client still active")
        } catch is CancellationError { }
    }
    static func training() throws {
        let today = try decode(Today.self,#"""
        {"date":"2026-12-25","week":[],"has_program":true,"session":{"id":9,"date":"2026-12-24","title":"A",
        "status":"active","exercises":[
          {"id":1,"name":"A","kind":"strength","target_sets":2,"target_reps":"6–8","target_weight":5,
           "rest_sec":45,"sets":[{"id":1,"weight":5,"reps":6}]},
          {"id":3,"name":"C","kind":"core","target_sets":2,"target_reps":"30秒","target_weight":0,"rest_sec":0,"sets":[]},
          {"id":2,"name":"B","kind":"warmup","target_sets":3,"target_reps":"5分钟","target_weight":0,
           "rest_sec":0,"sets":[{"id":2,"weight":0,"reps":5}]}]}}
        """#)
        guard let session = today.session else { throw Problem("missing session") }
        try require(today.active && today.startTitle == nil && !today.completed,"overnight workout")
        try require(session.volume == 30 && session.done == 1 && session.ordered.first?.id == 2,"volume and timed completion")
        try require(session.focus(2,afterLogging:true)?.id == 1 && session.next(after:1)?.unit == "秒","next set")
        let request = SetRequest(request_id:UUID().uuidString, weight:5,reps:6,rpe:nil)
        let json = try JSONSerialization.jsonObject(with:JSONEncoder().encode(request)) as? [String:Any]
        try require(json?["request_id"] as? String == request.request_id,"set deduplication")
        var rest = Countdown(deadline:Date(timeIntervalSince1970:60),total:60,session:9,label:"A",detail:"")
        try require(rest.remaining(at:Date(timeIntervalSince1970:59.1)) == 1,"rounding")
        let anchor = Date(timeIntervalSince1970:0)
        var watch = Stopwatch(exercise:1,weight:0,minutes:true,requestID:UUID(),start:anchor)
        watch.toggle(at:anchor.addingTimeInterval(60))
        try require(watch.elapsed(anchor.addingTimeInterval(75)) == 60,"pause")
        watch.toggle(at:anchor.addingTimeInterval(90))
        let timed = watch.finish(at:anchor.addingTimeInterval(120))
        let retry = watch.finish(at:anchor.addingTimeInterval(300))
        try require(timed.reps == 2 && retry.reps == 2 && timed.request_id == retry.request_id,"rounded minutes and retry identity")
        var seconds = Stopwatch(exercise:2,weight:0,minutes:false,requestID:UUID(),start:anchor)
        try require(seconds.finish(at:anchor.addingTimeInterval(30.9)).reps == 30,"whole seconds")
        rest.extend()
        let restored = try JSONDecoder().decode(Countdown.self,from:JSONEncoder().encode(rest))
        try require(restored.remaining(at:Date(timeIntervalSince1970:61)) == 29 && restored.total == 90,"timer restore")
        try require(restored.remaining(at:Date(timeIntervalSince1970:100)) == 0,"timer deadline")
        try require(LocalDay.parse("2026-02-29") == nil && LocalDay.parse("2028-02-29") != nil,"calendar")
        var day = PlanDay(name:"test",exercises:[Move(name:"B",kind:.stretch,reps:"3"),Move(name:"A")])
        let checked = try day.checked()
        try require(checked.exercises.last?.reps == "3分钟" && checked.exercises.last?.sets == 1,"stretch ordering")
        day.type = "cardio"
        try rejects { _ = try day.checked() }
        let detail = try decode(PlanDetail.self,#"{"index":0,"revision":"v1","day":{"name":"休息","type":"rest","exercises":[]}}"#)
        try PlanScope.weekly(0).check(detail)
        try rejects { try PlanScope.date("2026-12-24").check(detail) }
        try rejects { try PlanScope.weekly(1).check(detail) }
    }
    static func nutrition() throws {
        let food = Food(name:"demo",grams:50,calories_per_100g:101.1,protein_per_100g:1.1,carbs_per_100g:2.2,fat_per_100g:1.5)
        let one = try Food.totals([food])
        try require(one == [50.6,0.6,1.1,0.8],"half-up portion")
        try require(try Food.totals([food,food]) == food.nutrients,"sum before rounding")
        try rejects { _ = try Food.totals([Food(name:"A",grams:.infinity)]) }
        try rejects { _ = try Food.totals(Array(repeating:food,count:13)) }
        let key = UUID().uuidString
        let request = try MealRequest(key:key,date:"2026-12-24",meal:"加餐",description:"demo",values:one)
        try require(request.request_id == key && request.calories == 50.6,"meal confirmation")
        let data = try JSONEncoder().encode(request)
        let retry = try JSONDecoder().decode(MealRequest.self, from: data)
        try require(retry.request_id == key && retry.description == request.description && retry.calories == request.calories,"pending meal recovery")
    }
    static func coach() throws {
        let status = try decode(AIStatus.self,#"{"configured":true,"available":true,"api_key_saved":true,"base_url":"https://a.invalid/v1"}"#)
        let kept = try AIRequest(address:"https://a.invalid/v1/",model:"demo",kind:"responses",vision:false,key:"",saved:status)
        try require(kept.api_key == nil,"retain key for original service")
        try rejects { _ = try AIRequest(address:"https://b.invalid",model:"demo",kind:"responses",vision:false,key:"",saved:status) }
        let fixture = #"{"request_id":"abc","thread":"coach","message":"demo","state":"failed","photo":false,"position":1,"attempt":0,"elapsed_ms":200,"result":{"actions":[{"uncertain":true}]}}"#
        let task = try decode(CoachTask.self,fixture)
        try require(!task.canRetry && !task.pending,"uncertain writes")
        try require(try decode(CoachTask.self,fixture.replacingOccurrences(of:"failed",with:"paused")).pending,"paused queue")
        let row = #"{"rank":1,"sets":2,"sessions":1,"name":"A","volume":100,"is_me":true}"#
        let board = try decode(Ranking.self,"{\"title\":\"T\",\"subtitle\":\"S\",\"timezone\":\"UTC\",\"entries\":[\(row),\(row)]}")
        try require(board.podium.isEmpty,"ties")
    }
    static func art() throws {
        struct Part: Decodable { let data: String }
        struct Art: Decodable { let gear: [String:[Part]]; let badges: [String:[String]]; let layers: [Part] }
        let art = try JSONDecoder().decode(Art.self,from:Data(contentsOf:URL(fileURLWithPath:"Evolve/Artwork.json")))
        try require(art.gear.count == 49 && art.badges.count == 9,"equipment and honors")
        struct Side: Decodable { let parts:[String:[String]] }
        let source = URL(fileURLWithPath:"../app/src/main/assets/body_paths.json")
        let figures = try JSONDecoder().decode([String:[String:Side]].self,from:Data(contentsOf:source))
        var paths = (art.layers + art.gear.values.flatMap { $0 }).map(\.data)
        for sides in figures.values { for side in sides.values { paths += side.parts.values.flatMap { $0 } } }
        for path in paths {
            let box = VectorPath.make(path).boundingBoxOfPath
            try require(!box.isNull && box.width.isFinite && box.height.isFinite && box.width < 3000,"vector bounds")
        }
    }
    static func snapshots(_ folder: String) throws {
        func read<T: Decodable>(_ name: String, _ type: T.Type) throws -> T {
            let data = try Data(contentsOf:URL(fileURLWithPath:folder).appendingPathComponent(name))
            return try JSONDecoder().decode(type,from:data)
        }
        let today = try read("today",Today.self)
        try require(today.active && today.session?.volume == 40, "server deduplicated set")
        let account = try read("personal",Personal.self)
        try require(account.checked && !account.active.isEmpty,"personal")
        _ = try read("history",[Version].self)
        _ = try read("plan",PlanDetail.self)
        _ = try read("program",ProgramResponse.self)
        _ = try read("gear",Equipment.self)
        _ = try read("strength",[Strength].self)
        _ = try read("review",ReviewState.self)
        _ = try read("ai",AIStatus.self)
        let tasks = try read("tasks",[CoachTask].self)
        try require(tasks.map(\.state).sorted() == ["cancelled","paused"],"pause following coach task")
        let resumed = try read("resumed",CoachTask.self)
        try require(resumed.state == "queued" && resumed.id == tasks.first(where: \.pending)?.id,"resume task")
        _ = try read("activity",ActivitySummary.self)
        _ = try read("stats",TrainingStats.self)
        _ = try read("summary",DietStats.self)
        _ = try read("board",Ranking.self)
        let finished = try read("finished",Workout.self)
        try require(!finished.active && finished.volume == 40,"completed workout")
        let report = try read("report",Report.self)
        try require(report.session_id == finished.id,"report for completed session")
        _ = try read("reports",[Report].self)
        _ = try read("updatedStrength",[Strength].self)
        let history = try read("historySessions",[Workout].self)
        try require(history.first?.id == finished.id,"session history")
        let stats = try read("completedStats",TrainingStats.self)
        try require(stats.totals.volume == finished.volume,"completed session totals")
        let snapshot = try read("lockedDay",PlanDetail.self)
        try require(snapshot.session_status == finished.status,"day snapshot")
        let diet = try read("diet",Diet.self)
        try require(diet.meals.count == 1,"server deduplicated meal")
        _ = try read("newProfile",ProfileSnapshot.self)
        try require(try read("newDiet",Diet.self).meals.isEmpty,"isolate meals after joining")
        try require(try read("newToday",Today.self).session == nil,"isolate training after joining")
        try require(try read("newTasks",[CoachTask].self).isEmpty,"isolate tasks after joining")
        print("PASS · Decoded isolated backend responses")
    }
}
