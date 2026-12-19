import SwiftUI
import TrackerCore

struct ApplicationsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var tile: Tile = .all
    @State private var adding = false
    @State private var showSettings = false

    private var shown: [Application] { model.apps.filter(tile.matches) }

    var body: some View {
        NavigationStack {
            List {
                Section {
                    LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 10) {
                        ForEach(Tile.allCases, id: \.self) { item in
                            Button { tile = item } label: {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text("\(item.count(in: model.apps))").font(.title.bold())
                                    Text(item.label).font(.caption).foregroundStyle(.secondary)
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(12)
                                .background(RoundedRectangle(cornerRadius: 12).fill(Color(.secondarySystemGroupedBackground)))
                                .overlay(RoundedRectangle(cornerRadius: 12).stroke(tile == item ? Color.accentColor : .clear, lineWidth: 2))
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel("\(item.label): \(item.count(in: model.apps))")
                            .accessibilityAddTraits(tile == item ? .isSelected : [])
                        }
                    }
                    .listRowInsets(EdgeInsets())
                    .listRowBackground(Color.clear)
                }
                Section {
                    if shown.isEmpty {
                        ContentUnavailableView(model.apps.isEmpty ? "No applications yet" : "Nothing in this group",
                                               systemImage: "tray",
                                               description: Text(model.apps.isEmpty ? "Tap + to add the first place you applied." : "Choose Total to see everything."))
                    }
                    ForEach(shown) { app in
                        NavigationLink(value: app.id) { ApplicationRow(app: app) }
                    }
                    .onDelete { offsets in offsets.map { shown[$0].id }.forEach(model.delete) }
                }
            }
            .navigationTitle("Applications")
            .navigationDestination(for: UUID.self) { ApplicationDetail(id: $0) }
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button { showSettings = true } label: { Label("Settings and privacy", systemImage: "lock.shield") }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { adding = true } label: { Label("Add application", systemImage: "plus") }
                }
            }
            .sheet(isPresented: $adding) { ApplicationForm(original: nil) }
            .sheet(isPresented: $showSettings) { SettingsView() }
            .alert("Something went wrong", isPresented: Binding(get: { model.errorMessage != nil }, set: { if !$0 { model.errorMessage = nil } })) {
                Button("OK", role: .cancel) {}
            } message: { Text(model.errorMessage ?? "") }
        }
    }
}

struct ApplicationRow: View {
    let app: Application

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                Text(app.company).font(.headline)
                Spacer()
                StatusBadge(status: app.status)
            }
            Text(app.jobID.isEmpty ? app.role : "\(app.role) · \(app.jobID)").font(.subheadline).foregroundStyle(.secondary)
            StepBar(steps: TrackerRules.steps(for: app))
        }
        .padding(.vertical, 4)
    }
}

struct StatusBadge: View {
    let status: Status

    private var color: Color {
        switch status {
        case .offer: return .green
        case .assessment, .interview: return .orange
        case .rejected, .withdrawn, .noResponse: return .red
        case .draft: return .gray
        default: return .blue
        }
    }

    var body: some View {
        Text(status.label).font(.caption.weight(.semibold))
            .padding(.horizontal, 8).padding(.vertical, 3)
            .background(Capsule().fill(color.opacity(0.18)))
            .foregroundStyle(color)
    }
}

/// The progress bar. Shape and symbol carry the meaning as well as colour, for colour-blind users.
struct StepBar: View {
    let steps: [Step]

    var body: some View {
        HStack(spacing: 4) {
            ForEach(Array(steps.enumerated()), id: \.offset) { _, step in
                VStack(spacing: 3) {
                    Image(systemName: symbol(step.state)).foregroundStyle(color(step.state))
                    Text(step.label).font(.system(size: 9)).foregroundStyle(.secondary).lineLimit(1).minimumScaleFactor(0.7)
                }
                .frame(maxWidth: .infinity)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(steps.map { "\($0.label): \(word($0.state))" }.joined(separator: ", "))
    }

    private func symbol(_ state: StepState) -> String {
        switch state { case .done: return "checkmark.circle.fill"; case .todo: return "circle"; case .stopped: return "xmark.circle.fill" }
    }
    private func color(_ state: StepState) -> Color {
        switch state { case .done: return .accentColor; case .todo: return .secondary; case .stopped: return .red }
    }
    private func word(_ state: StepState) -> String {
        switch state { case .done: return "done"; case .todo: return "not yet"; case .stopped: return "ended here" }
    }
}
