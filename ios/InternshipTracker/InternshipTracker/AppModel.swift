import Foundation
import LocalAuthentication
import SwiftUI
import TrackerCore

/// The one place the screens read from and write to. It has no network code:
/// everything lives in the app's private folder on this device.
@MainActor
final class AppModel: ObservableObject {
    @Published private(set) var apps: [Application] = []
    @Published var locked = false
    @Published var errorMessage: String?
    @AppStorage("requireUnlock") var requireUnlock = false

    private let storage: Storage?

    init() {
        storage = try? Storage.onDevice()
        do {
            apps = try storage?.load() ?? []
        } catch {
            errorMessage = "Your saved applications could not be read. Nothing has been changed or deleted."
        }
        locked = requireUnlock
    }

    // ---------- changing applications ----------

    /// Adds a new application or saves changes to an existing one. Returns what is wrong, if anything.
    func save(_ app: Application, allowDuplicate: Bool = false) -> String? {
        if let problem = TrackerRules.problem(with: app) { return problem }
        if !allowDuplicate, let twin = TrackerRules.duplicate(of: app, in: apps) {
            return "You already track \(twin.company) · \(twin.role). Save again to add it anyway."
        }
        var next = apps
        if let index = next.firstIndex(where: { $0.id == app.id }) { next[index] = app } else { next.append(app) }
        return write(next)
    }

    func setStatus(_ status: Status, for id: UUID) {
        guard let index = apps.firstIndex(where: { $0.id == id }) else { return }
        var next = apps
        TrackerRules.setStatus(status, on: &next[index], today: Date())
        _ = write(next)
    }

    func delete(_ id: UUID) {
        _ = write(apps.filter { $0.id != id })
    }

    /// Deletes every application and every setting. Nothing is kept anywhere.
    func deleteEverything() {
        do {
            try storage?.deleteEverything()
            apps = []
            requireUnlock = false
            if let bundle = Bundle.main.bundleIdentifier { UserDefaults.standard.removePersistentDomain(forName: bundle) }
        } catch {
            errorMessage = "Deleting failed. Your data is still on this device. Try again."
        }
    }

    private func write(_ next: [Application]) -> String? {
        do {
            try storage?.save(next)
            apps = next  // the screen changes only after the save worked
            return nil
        } catch {
            return "Saving failed, so nothing was changed. Check that your phone has free space."
        }
    }

    // ---------- the lock ----------

    func lockIfEnabled() { if requireUnlock { locked = true } }

    /// Asks the phone to check Face ID, Touch ID or the passcode. The app never sees any of them:
    /// the phone only answers yes or no.
    func unlock() {
        let context = LAContext()
        var failure: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &failure) else {
            // The phone has no passcode at all, so there is nothing to check against.
            locked = false
            return
        }
        context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "Unlock your applications") { ok, _ in
            Task { @MainActor in if ok { self.locked = false } }
        }
    }
}
