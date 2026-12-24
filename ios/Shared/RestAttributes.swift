#if os(iOS)
import ActivityKit
import Foundation

struct RestAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        let range: ClosedRange<Date>
    }
    let title: String
}
#endif
