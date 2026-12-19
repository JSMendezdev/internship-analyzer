import SwiftUI
import TrackerCore

struct ApplicationDetail: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    let id: UUID
    @State private var editing = false
    @State private var confirmDelete = false

    private var app: Application? { model.apps.first { $0.id == id } }

    var body: some View {
        if let app {
            List {
                Section {
                    VStack(alignment: .leading, spacing: 10) {
                        Text(app.role).font(.headline)
                        StepBar(steps: TrackerRules.steps(for: app))
                    }
                    Picker("Status", selection: Binding(get: { app.status }, set: { model.setStatus($0, for: id) })) {
                        ForEach(Status.allCases, id: \.self) { Text($0.label).tag($0) }
                    }
                }
                Section("Details") {
                    if !app.jobID.isEmpty { LabeledContent("Job ID", value: app.jobID) }
                    if let applied = app.dateApplied { LabeledContent("Applied", value: applied.formatted(date: .abbreviated, time: .omitted)) }
                    if let checked = app.lastChecked { LabeledContent("Last checked", value: checked.formatted(date: .abbreviated, time: .omitted)) }
                    if let link = app.safeLink { Link("Open posting", destination: link) }
                }
                if !app.notes.isEmpty { Section("Notes") { Text(app.notes) } }
                if !app.history.isEmpty {
                    Section("History") {
                        ForEach(Array(app.history.enumerated()), id: \.offset) { _, change in
                            LabeledContent(change.status.label, value: change.date.formatted(date: .abbreviated, time: .omitted))
                        }
                    }
                }
                Section {
                    Button("Delete this application", role: .destructive) { confirmDelete = true }
                }
            }
            .navigationTitle(app.company)
            .toolbar { Button("Edit") { editing = true } }
            .sheet(isPresented: $editing) { ApplicationForm(original: app) }
            .confirmationDialog("Delete \(app.company)?", isPresented: $confirmDelete, titleVisibility: .visible) {
                Button("Delete", role: .destructive) { model.delete(id); dismiss() }
            } message: { Text("This cannot be undone.") }
        } else {
            ContentUnavailableView("Deleted", systemImage: "trash")
        }
    }
}

struct ApplicationForm: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    let original: Application?
    @State private var draft = Application(company: "", role: "")
    @State private var hasApplied = true
    @State private var applied = Date()
    @State private var problem: String?
    @State private var warnedDuplicate = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Company", text: $draft.company).textInputAutocapitalization(.words)
                    TextField("Role", text: $draft.role).textInputAutocapitalization(.words)
                    TextField("Job ID (optional)", text: $draft.jobID).autocorrectionDisabled()
                    TextField("Link to posting (optional)", text: $draft.link)
                        .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                }
                Section {
                    Picker("Status", selection: $draft.status) {
                        ForEach(Status.allCases, id: \.self) { Text($0.label).tag($0) }
                    }
                    Toggle("I have applied", isOn: $hasApplied)
                    if hasApplied { DatePicker("Date applied", selection: $applied, in: ...Date(), displayedComponents: .date) }
                }
                Section("Notes") { TextEditor(text: $draft.notes).frame(minHeight: 100) }
                if let problem { Section { Text(problem).foregroundStyle(.red) } }
            }
            .navigationTitle(original == nil ? "Add application" : "Edit application")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Save", action: save) }
            }
            .onAppear {
                if let original {
                    draft = original
                    hasApplied = original.dateApplied != nil
                    applied = original.dateApplied ?? Date()
                }
            }
        }
    }

    private func save() {
        draft.dateApplied = hasApplied ? applied : nil
        if original == nil && draft.history.isEmpty { draft.lastChecked = Date() }
        problem = model.save(draft, allowDuplicate: warnedDuplicate)
        if problem == nil { dismiss() } else if problem?.hasPrefix("You already track") == true { warnedDuplicate = true }
    }
}
