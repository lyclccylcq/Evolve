import SwiftUI

extension Color {
    static func rgb(_ n: Int) -> Color {
        Color(red: Double(n >> 16) / 255, green: Double(n >> 8 & 255) / 255, blue: Double(n & 255) / 255)
    }
    static func pair(_ light: Int, _ dark: Int) -> Color {
        #if os(iOS)
        Color(uiColor: UIColor { traits in
            let n = traits.userInterfaceStyle == .dark ? dark : light
            return UIColor(red: CGFloat(n >> 16) / 255, green: CGFloat(n >> 8 & 255) / 255,
                           blue: CGFloat(n & 255) / 255, alpha: 1)
        })
        #else
        rgb(light)
        #endif
    }
    static let paper = pair(0xFCFBF8, 0x181A19)
    static let card = pair(0xF1F2EF, 0x242725)
    static let well = pair(0xE5E8E3, 0x323634)
    static let ink = pair(0x1D211E, 0xF6F5ED)
    static let muted = pair(0x515953, 0xB8BDB9)
    static let brand = pair(0xFF793E, 0xFF8B53)
    static let action = pair(0x983907, 0xFFAD81)
    static let soft = pair(0xFFE6D8, 0x512E1E)
    static let panel = pair(0x232824, 0x353B37)
    static let greens = [well, pair(0xBECCA9,0x344E34), pair(0x91AA76,0x54704A), pair(0x64834E,0x7A9B63), pair(0x3D5C35,0xA2BF7D)]
}

struct ActionStyle: ButtonStyle {
    var strong = true
    @Environment(\.isEnabled) var enabled
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.headline).multilineTextAlignment(.center)
            .frame(maxWidth: .infinity, minHeight: 48).padding(.horizontal, 8)
            .foregroundStyle(strong ? Color.rgb(0x201B17) : .action)
            .background(strong ? Color.brand : .soft, in: RoundedRectangle(cornerRadius: 16))
            .opacity(enabled ? (configuration.isPressed ? 0.7 : 1) : 0.5)
    }
}

extension View {
    func tile(_ color: Color = .card) -> some View {
        padding(16).frame(maxWidth: .infinity, alignment: .leading)
            .background(color, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
    }
    func hint() -> some View { font(.subheadline).foregroundStyle(Color.muted).fixedSize(horizontal: false, vertical: true) }
    func field() -> some View {
        textFieldStyle(.plain).padding(.horizontal, 14).frame(minHeight: 48)
            .background(Color.well, in: RoundedRectangle(cornerRadius: 13))
    }
    func decimal() -> some View {
        #if os(iOS)
        keyboardType(.decimalPad)
        #else
        self
        #endif
    }
    func literal() -> some View {
        #if os(iOS)
        textInputAutocapitalization(.never).autocorrectionDisabled()
        #else
        self
        #endif
    }
    func screen(_ title: String) -> some View {
        #if os(iOS)
        self.navigationTitle(title).navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(Color.paper, for: .navigationBar)
        #else
        self.navigationTitle(title)
        #endif
    }
    func handling(_ work: Work) -> some View {
        modifier(WorkStatus(work: work))
    }
}

struct Page<Content: View>: View {
    @ViewBuilder let content: () -> Content
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16, content: content)
                .padding(.horizontal, 20).padding(.vertical, 14)
                .frame(maxWidth: 720, alignment: .leading).frame(maxWidth: .infinity)
        }.scrollDismissesKeyboard(.interactively).background(Color.paper.ignoresSafeArea())
    }
}

@Observable @MainActor
final class Work {
    var busy = false
    var notice: String?
    func run(_ block: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        busy = true
        Task {
            defer { busy = false }
            do { try await block() }
            catch is CancellationError { }
            catch { notice = error.localizedDescription }
        }
    }
}
struct WorkStatus: ViewModifier {
    var work: Work
    func body(content: Content) -> some View {
        content.disabled(work.busy)
            .overlay { if work.busy { ProgressView().padding(22).background(.regularMaterial, in: Circle()) } }
            .interactiveDismissDisabled(work.busy)
            .alert("Evolve", isPresented: Binding(get: { work.notice != nil }, set: { if !$0 { work.notice = nil } })) {
                Button("好", role: .cancel) {}
            } message: { Text(work.notice ?? "") }
    }
}

/// Request identity also guards against an earlier read arriving after a write or period change.
struct Remote<Value: Decodable, Content: View>: View {
    @Environment(Account.self) var account
    @Environment(\.scenePhase) var phase
    let path: String
    let query: [String:String]
    let content: (Value) -> Content
    @State private var value: Value?
    @State private var problem: String?
    @State private var current = UUID()
    @State private var loaded = ""

    init(_ type: Value.Type, _ path: String, query: [String:String] = [:],
         @ViewBuilder content: @escaping (Value) -> Content) {
        self.path = path
        self.query = query
        self.content = content
    }
    private var endpoint: String { path + query.keys.sorted().map { $0 + "=" + (query[$0] ?? "") }.joined(separator: "&") }
    var body: some View {
        Group {
            if let value, loaded == endpoint {
                VStack(spacing: 0) {
                    if let problem { retry(problem) }
                    content(value)
                }
            } else if let problem {
                retry(problem).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .background(Color.paper.ignoresSafeArea())
        .task(id: endpoint + account.revision.uuidString) { await load() }
        .onChange(of: phase) { _, state in if state == .active { Task { await load() } } }
        .refreshable { await load() }
    }
    func retry(_ text: String) -> some View {
        VStack { Text(text).hint(); Button("重新加载") { Task { await load() } } }.padding()
    }
    func load() async {
        let ticket = UUID()
        current = ticket
        problem = nil
        do {
            let result = try await account.api.fetch(Value.self, path, query: query)
            guard current == ticket, !Task.isCancelled else { return }
            value = result
            loaded = endpoint
        } catch is CancellationError { }
        catch { if current == ticket { problem = error.localizedDescription } }
    }
}

struct Metric: View {
    let label: String
    let value: String
    init(_ label: String, _ value: String) { self.label = label; self.value = value }
    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label).font(.caption).opacity(0.8)
            Text(value).font(.title3.bold()).monospacedDigit().minimumScaleFactor(0.65).lineLimit(1)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct DetailRow: View {
    let label: String
    let subtitle: String
    let icon: String
    init(_ label: String, _ subtitle: String = "", icon: String = "") {
        self.label = label
        self.subtitle = subtitle
        self.icon = icon
    }
    var body: some View {
        HStack(spacing: 12) {
            if !icon.isEmpty { Image(systemName: icon).foregroundStyle(Color.action).frame(width: 24) }
            VStack(alignment: .leading, spacing: 5) {
                Text(label).font(.headline).foregroundStyle(Color.ink)
                if !subtitle.isEmpty { Text(subtitle).hint() }
            }
            Spacer()
            Image(systemName: "chevron.right").font(.caption.bold()).foregroundStyle(Color.muted)
        }.multilineTextAlignment(.leading).contentShape(Rectangle()).frame(minHeight: 42)
    }
}

struct EntryField: View {
    let label: String
    @Binding var text: String
    var numeric: Bool
    init(_ label: String, _ text: Binding<String>, numeric: Bool = false) {
        self.label = label
        _text = text
        self.numeric = numeric
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label).hint()
            if numeric { TextField(label, text: $text).decimal().field() }
            else { TextField(label, text: $text, axis: .vertical).lineLimit(1...6).field() }
        }
    }
}

struct ConfirmAction: View {
    let title: String
    let message: String
    var destructive = true
    let action: () -> Void
    @State private var confirming = false
    var body: some View {
        Button(title, role: destructive ? .destructive : nil) { confirming = true }
            .alert(title, isPresented: $confirming) {
                Button("取消", role: .cancel) {}
                Button("确认", role: destructive ? .destructive : nil, action: action)
            } message: { Text(message) }
    }
}

struct MarkdownText: View {
    let text: String
    init(_ value: String) { text = value }
    var body: some View {
        let parsed = try? AttributedString(markdown: text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))
        Text(parsed ?? AttributedString(text)).textSelection(.enabled).lineSpacing(5).fixedSize(horizontal: false, vertical: true)
    }
}
