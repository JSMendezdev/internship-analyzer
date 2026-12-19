import SwiftUI

@main
struct InternshipTrackerApp: App {
    @StateObject private var model = AppModel()
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            Group {
                if model.locked {
                    LockView()
                } else {
                    ApplicationsView()
                }
            }
            .environmentObject(model)
        }
        .onChange(of: phase) { _, now in
            // Lock again whenever the app leaves the screen, so a borrowed phone shows nothing.
            if now == .background { model.lockIfEnabled() }
        }
    }
}
