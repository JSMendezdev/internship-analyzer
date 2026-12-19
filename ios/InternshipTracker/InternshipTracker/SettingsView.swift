import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var confirmDelete = false
    @State private var deleted = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    NavigationLink { PrivacyView() } label: { Label("Your privacy", systemImage: "hand.raised.fill") }
                } footer: {
                    Text("No account. No tracking. Nothing leaves this phone.")
                }
                Section {
                    Toggle(isOn: $model.requireUnlock) { Label("Require Face ID or passcode", systemImage: "faceid") }
                } footer: {
                    Text("Asks each time the app is opened. The check is done by your phone; the app never sees your face, fingerprint or passcode.")
                }
                Section {
                    // One tap to reach, one tap to confirm. Deleting your data should never be hard.
                    Button(role: .destructive) { confirmDelete = true } label: {
                        Label("Delete all my data", systemImage: "trash.fill").frame(maxWidth: .infinity)
                    }
                    .disabled(model.apps.isEmpty && !model.requireUnlock)
                } footer: {
                    Text(deleted ? "Done. Nothing of yours is stored by this app now."
                                 : "Removes every application and setting from this phone, at once and for good. There is no copy anywhere else to delete.")
                }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Done") { dismiss() } }
            .confirmationDialog("Delete everything?", isPresented: $confirmDelete, titleVisibility: .visible) {
                Button("Delete all my data", role: .destructive) { model.deleteEverything(); deleted = true }
            } message: {
                Text("All \(model.apps.count) application(s) and your settings will be erased from this phone. This cannot be undone.")
            }
        }
    }
}

struct PrivacyView: View {
    private let promises: [(String, String, String)] = [
        ("iphone", "Stays on this phone", "Your applications are saved in this app's private folder and nowhere else."),
        ("person.crop.circle.badge.xmark", "No account", "There is nothing to sign up for, so there is no profile of you on a server."),
        ("wifi.slash", "No internet use", "The app never connects to the internet. The only time anything opens online is when you tap a posting link you saved yourself."),
        ("chart.bar.xaxis", "No tracking or ads", "No analytics, no advertising, no third-party code watching what you do."),
        ("lock.fill", "Locked with your phone", "The file is encrypted while your phone is locked. You can also require Face ID or your passcode to open the app."),
        ("trash.fill", "Delete in two taps", "Settings → Delete all my data erases everything at once. Deleting the app does the same."),
    ]

    var body: some View {
        List {
            Section {
                ForEach(promises, id: \.1) { icon, title, detail in
                    Label {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(title).font(.headline)
                            Text(detail).font(.subheadline).foregroundStyle(.secondary)
                        }
                    } icon: { Image(systemName: icon).foregroundStyle(.tint) }
                    .padding(.vertical, 4)
                }
            } footer: {
                Text("One thing to know: if you back up your phone to iCloud or a computer, this app's data is included in that backup like any other app's. That backup is yours and is controlled in your phone's settings.")
            }
        }
        .navigationTitle("Your privacy")
    }
}

struct LockView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(spacing: 16) {
            Image(systemName: "lock.fill").font(.system(size: 44)).foregroundStyle(.tint)
            Text("Internship Tracker").font(.title2.bold())
            Button("Unlock") { model.unlock() }.buttonStyle(.borderedProminent)
        }
        .onAppear { model.unlock() }
    }
}
