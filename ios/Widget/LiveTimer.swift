import ActivityKit
import WidgetKit
import SwiftUI

@main
struct LiveTimer: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: RestAttributes.self) { context in
            HStack {
                Image(systemName: "dumbbell.fill").font(.title2).foregroundStyle(.orange)
                VStack(alignment: .leading) {
                    Text("Evolve").font(.caption)
                    Text(context.isStale ? "计时结束" : context.attributes.title).bold()
                }
                Spacer()
                Text(timerInterval: context.state.range, countsDown: true)
                    .font(.largeTitle.bold()).monospacedDigit().multilineTextAlignment(.trailing)
            }.padding().foregroundStyle(.white).activityBackgroundTint(Color(red: 0.10, green: 0.12, blue: 0.11))
                .activitySystemActionForegroundColor(.orange)
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Label("Evolve", systemImage: "dumbbell.fill").foregroundStyle(.orange)
                }
                DynamicIslandExpandedRegion(.trailing) { Text(context.isStale ? "计时结束" : context.attributes.title) }
                DynamicIslandExpandedRegion(.bottom) {
                    ProgressView(timerInterval: context.state.range, countsDown: true).tint(.orange)
                }
            } compactLeading: {
                Image(systemName: "timer").foregroundStyle(.orange)
            } compactTrailing: {
                Text(timerInterval: context.state.range, countsDown: true)
                    .monospacedDigit().frame(width: 62).minimumScaleFactor(0.6)
            } minimal: {
                ProgressView(timerInterval: context.state.range, countsDown: true) { EmptyView() } currentValueLabel: { EmptyView() }
                    .progressViewStyle(.circular).tint(.orange)
            }
        }
    }
}
