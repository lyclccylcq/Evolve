import Foundation

struct Credentials: Codable {
    let server: URL
    let token: String
    var guide: Bool
    let scope: UUID

    static func endpoint(_ input: String, ai: Bool = false) throws -> URL {
        let raw = input.clean
        let text = raw.contains("://") ? raw : "https://" + raw
        guard !raw.contains("\\"), !raw.contains("%"), !raw.contains(where: \.isWhitespace),
              var parts = URLComponents(string: text), let host = parts.host?.lowercased(), !host.isEmpty,
              parts.user == nil, parts.password == nil, parts.fragment == nil, parts.query == nil,
              parts.port.map({ (1...65535).contains($0) }) ?? true,
              !parts.path.split(separator: "/").contains(where: { $0 == ".." || $0 == "." }) else {
            throw Problem("请填写有效的服务器根地址，不能包含账号、参数或片段")
        }
        var secure = parts.scheme?.lowercased() == "https"
        #if DEBUG
        if !ai && ["localhost","127.0.0.1","[::1]"].contains(host) && parts.scheme == "http" { secure = true }
        #endif
        guard secure else { throw Problem("请使用 HTTPS 连接") }
        parts.host = host
        if parts.port == 443 && parts.scheme == "https" { parts.port = nil }
        while parts.path.hasSuffix("/") { parts.path.removeLast() }
        if ai {
            guard !parts.path.contains("//"),
                  !["/responses","/chat/completions","/models"].contains(where: parts.path.hasSuffix)
            else { throw Problem("请使用 AI 服务根地址，去掉具体接口路径") }
        } else if !parts.path.hasSuffix("/api") { parts.path += "/api" }
        parts.path += "/"
        guard let url = parts.url else { throw Problem("无效地址") }
        return url
    }
}

struct Ack: Decodable { let ok: Bool?; let message: String?; let changed: Bool? }
struct Admission: Decodable { let token: String }
struct ServerError: Decodable, LocalizedError {
    var status = 0
    var retryAfter: Int?
    let detail, code, diagnosis: String?
    let remaining_attempts: Int?
    enum CodingKeys: String, CodingKey { case detail, code, diagnosis, remaining_attempts }

    static func make(_ response: HTTPURLResponse, body: Data) -> ServerError {
        var error = (try? JSONDecoder().decode(Self.self, from: body))
            ?? Self(detail: nil, code: nil, diagnosis: nil, remaining_attempts: nil)
        error.status = response.statusCode
        error.retryAfter = response.value(forHTTPHeaderField: "Retry-After").flatMap(Int.init)
        return error
    }

    var errorDescription: String? {
        if [401, 403].contains(status) { return "访问口令无效或没有权限，请核对账号和服务器" }
        if let seconds = retryAfter { return "尝试次数过多，请在 \(seconds) 秒后重试" }
        if let remaining_attempts { return "邀请码无效，还可尝试 \(remaining_attempts) 次" }
        if let reason = Self.reason(diagnosis ?? code) { return reason }
        if status == 409 { return "记录已改变，请刷新并核对后再操作" }
        if status == 429 { return "请求过多或已达到额度，请稍后重试" }
        if status == 426 { return "请升级客户端后重试" }
        if [400, 404, 422].contains(status), let detail, detail.count < 240,
           !detail.contains("://"), !detail.contains("Bearer"), !detail.contains("sk-") { return detail }
        return "请求未成功（\(status)），请核对记录后再试"
    }

    static func reason(_ code: String?) -> String? {
        switch code {
        case "ai_credentials_rejected", "ai_invalid_provider_config": return "请检查 AI 设置中的接口、模型和 Key 权限"
        case "ai_connect_timeout", "ai_write_timeout", "ai_connection_failed": return "服务器未能连接 AI 服务，请检查服务地址和网络"
        case "ai_timeout": return "等待教练超时，请先核对执行结果"
        case "ai_rate_limited", "ai_test_rate_limited", "evolve_daily_limit": return "请求过于频繁或额度已用完"
        case "ai_input_too_long": return "输入过长，请精简后重试"
        case "coach_server_error", "ai_storage_unavailable": return "教练处理或保存时出错，请核对结果"
        default: return nil
        }
    }
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

/// One ephemeral session per login. Never reissue an uncertain mutation with a fresh identifier.
final class API {
    private let session: URLSession
    private let base: URL
    private let token: String
    private let lock = NSLock()
    private var closed = false

    init(_ base: URL, token: String, configuration: URLSessionConfiguration = .ephemeral) {
        self.base = base
        self.token = token
        configuration.httpShouldSetCookies = false
        configuration.urlCache = nil
        configuration.urlCredentialStorage = nil
        configuration.timeoutIntervalForRequest = 180
        session = URLSession(configuration: configuration, delegate: NoRedirect(), delegateQueue: nil)
    }
    func invalidate() {
        lock.withLock { closed = true }
        session.invalidateAndCancel()
    }

    func request(_ path: String, method: String, query: [String: String], body: Data?, key: String?) throws -> URLRequest {
        let components = path.split(separator: "/", omittingEmptySubsequences: false)
        guard components.allSatisfy({ !$0.isEmpty && $0 != ".." && $0 != "." && !$0.contains("%") }),
              var url = URLComponents(url: base, resolvingAgainstBaseURL: false) else { throw Problem("路径无效") }
        url.path += path
        if !query.isEmpty {
            url.queryItems = query.keys.sorted().map { URLQueryItem(name: $0, value: query[$0]) }
            url.percentEncodedQuery = url.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        }
        guard let target = url.url else { throw Problem("无法建立请求") }
        var result = URLRequest(url: target)
        result.httpMethod = method
        if !token.isEmpty && path != "join" {
            result.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        }
        result.setValue(TimeZone.autoupdatingCurrent.identifier, forHTTPHeaderField: "X-Timezone")
        if let key { result.setValue(key, forHTTPHeaderField: "Request-Id") }
        if let body {
            result.setValue("application/json", forHTTPHeaderField: "Content-Type")
            result.httpBody = body
        }
        return result
    }

    func bytes(_ path: String, method: String = "GET", query: [String: String] = [:],
               body: Data? = nil, key: String? = nil) async throws -> Data {
        try Task.checkCancellation()
        guard !lock.withLock({ closed }) else { throw CancellationError() }
        let req = try request(path, method: method, query: query, body: body, key: key)
        let pair: (Data, URLResponse)
        do { pair = try await session.data(for: req) }
        catch {
            if Task.isCancelled || lock.withLock({ closed }) { throw CancellationError() }
            throw Problem(method == "GET" ? "无法连接服务器，请检查网络和地址" : "连接中断，结果暂未确认。请先核对记录，避免重复操作。")
        }
        try Task.checkCancellation()
        guard !lock.withLock({ closed }) else { throw CancellationError() }
        guard let http = pair.1 as? HTTPURLResponse else { throw Problem("无效响应") }
        guard (200...299).contains(http.statusCode) else { throw ServerError.make(http, body: pair.0) }
        return pair.0
    }

    func fetch<T: Decodable>(_ type: T.Type, _ path: String, method: String = "GET",
                             query: [String: String] = [:], body: (any Encodable)? = nil, key: String? = nil) async throws -> T {
        let data = try await bytes(path, method: method, query: query, body: try body.map { try JSONEncoder().encode($0) }, key: key)
        do { return try JSONDecoder().decode(type, from: data) }
        catch { throw Problem("服务器返回的数据不完整，请刷新核对") }
    }

    func delete(_ path: String) async throws {
        let result = try await fetch(Ack.self, path, method: "DELETE")
        guard result.ok == true else { throw Problem("删除结果未确认，请刷新核对") }
    }
}

/// The profile store can contain both numbers and strings from earlier clients.
struct ProfileSnapshot: Decodable {
    var values: [String:String]
    private enum Scalar: Decodable {
        case text(String)
        init(from decoder: Decoder) throws {
            let single = try decoder.singleValueContainer()
            if let s = try? single.decode(String.self) { self = .text(s) }
            else if let n = try? single.decode(Decimal.self) { self = .text(NSDecimalNumber(decimal:n).stringValue) }
            else if let b = try? single.decode(Bool.self) { self = .text(String(b)) }
            else if single.decodeNil() { self = .text("") }
            else { throw Problem("资料格式不正确") }
        }
    }
    init(from decoder: Decoder) throws {
        let fields = try [String:Scalar](from: decoder)
        values = fields.mapValues { switch $0 { case .text(let s): return s } }
    }
}

extension API {
    func profile(_ patch: [String:String]? = nil) async throws -> [String:String] {
        try await fetch(ProfileSnapshot.self,"profile",method:patch == nil ? "GET" : "PUT",body:patch).values
    }
}
