import Foundation

/// Where an application stands. The raw values match the desktop tracker's words exactly.
public enum Status: String, Codable, CaseIterable, Sendable {
    case draft, submitted
    case underReview = "under_review"
    case assessment, interview, offer, rejected, withdrawn
    case noResponse = "no_response"

    public var label: String {
        switch self {
        case .draft: return "Draft"
        case .submitted: return "Submitted"
        case .underReview: return "Under review"
        case .assessment: return "Assessment"
        case .interview: return "Interview"
        case .offer: return "Offer"
        case .rejected: return "Rejected"
        case .withdrawn: return "Withdrawn"
        case .noResponse: return "No response"
        }
    }

    /// The steps of the progress bar, in order.
    public static let stages: [Status] = [.submitted, .underReview, .assessment, .interview, .offer]
    /// Statuses that mean the application is over without an offer.
    public static let ended: Set<Status> = [.rejected, .withdrawn, .noResponse]
}

public struct StatusChange: Codable, Equatable, Sendable {
    public var status: Status
    public var date: Date
    public init(status: Status, date: Date) { self.status = status; self.date = date }
}

public struct Application: Codable, Identifiable, Equatable, Sendable {
    public var id: UUID
    public var company: String
    public var role: String
    public var status: Status
    public var jobID: String
    public var link: String
    public var dateApplied: Date?
    public var lastChecked: Date?
    public var notes: String
    public var history: [StatusChange]

    public init(id: UUID = UUID(), company: String, role: String, status: Status = .submitted,
                jobID: String = "", link: String = "", dateApplied: Date? = nil,
                lastChecked: Date? = nil, notes: String = "", history: [StatusChange] = []) {
        self.id = id; self.company = company; self.role = role; self.status = status
        self.jobID = jobID; self.link = link; self.dateApplied = dateApplied
        self.lastChecked = lastChecked; self.notes = notes; self.history = history
    }

    /// The link, but only if it is an ordinary web address. Anything else (for example a
    /// `javascript:` or `file:` address pasted by mistake) is never opened.
    public var safeLink: URL? {
        guard let url = URL(string: link.trimmingCharacters(in: .whitespaces)),
              let scheme = url.scheme?.lowercased(), scheme == "https" || scheme == "http",
              url.host != nil else { return nil }
        return url
    }
}

/// The four summary tiles. Each rule is written once and used both to count and to filter,
/// so a tile's number always equals the rows it shows.
public enum Tile: String, CaseIterable, Sendable {
    case all, active, progress, offers

    public var label: String {
        switch self {
        case .all: return "Total"
        case .active: return "Active"
        case .progress: return "Assessment or interview"
        case .offers: return "Offers"
        }
    }

    public func matches(_ app: Application) -> Bool {
        switch self {
        case .all: return true
        case .active: return app.status != .draft && !Status.ended.contains(app.status)
        case .progress: return app.status == .assessment || app.status == .interview
        case .offers: return app.status == .offer
        }
    }

    public func count(in apps: [Application]) -> Int { apps.filter(matches).count }
}

public enum StepState: Equatable, Sendable { case done, todo, stopped }

public struct Step: Equatable, Sendable {
    public var label: String
    public var state: StepState
}

public enum TrackerRules {
    /// The stages this application actually reached, from its history and current status.
    public static func reached(_ app: Application) -> Set<Status> {
        var seen = Set(app.history.map(\.status))
        seen.insert(app.status)
        var got = seen.intersection(Status.stages)
        // Nobody is reviewed, assessed or interviewed without having applied, so any later
        // stage (or an applied date) means "Submitted" happened, even if it was never recorded.
        if !got.isEmpty || app.dateApplied != nil && app.status != .draft { got.insert(.submitted) }
        return got
    }

    /// The progress bar as data. A stage is only ticked if the application really reached it;
    /// an ended application stops, marked, at the last stage it reached.
    public static func steps(for app: Application) -> [Step] {
        let got = reached(app)
        if Status.ended.contains(app.status) {
            guard let last = Status.stages.lastIndex(where: got.contains) else {
                return [Step(label: "Not submitted", state: .stopped)]
            }
            return Status.stages[..<last].map { Step(label: $0.label, state: got.contains($0) ? .done : .todo) }
                + [Step(label: Status.stages[last].label, state: .stopped)]
        }
        return Status.stages.map { Step(label: $0.label, state: got.contains($0) ? .done : .todo) }
    }

    /// An existing application for the same job: same company and role, and the same job ID
    /// when both have one. Capital letters and stray spaces do not count as differences.
    public static func duplicate(of new: Application, in apps: [Application]) -> Application? {
        func tidy(_ text: String) -> String { text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }
        return apps.first { old in
            guard old.id != new.id, tidy(old.company) == tidy(new.company), tidy(old.role) == tidy(new.role) else { return false }
            let a = tidy(old.jobID), b = tidy(new.jobID)
            return a.isEmpty || b.isEmpty || a == b
        }
    }

    /// Returns what is wrong with the entry in plain words, or nil if it can be saved.
    public static func problem(with app: Application) -> String? {
        if app.company.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return "Enter the company name." }
        if app.role.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return "Enter the role." }
        if !app.link.trimmingCharacters(in: .whitespaces).isEmpty && app.safeLink == nil {
            return "The link must start with https:// or http://."
        }
        return nil
    }

    /// Changes the status and records it in the history, with the day it was checked.
    public static func setStatus(_ status: Status, on app: inout Application, today: Date) {
        if app.status != status {
            if app.history.isEmpty {
                // Remember where it started, or the bar would forget the first stage.
                app.history.append(StatusChange(status: app.status, date: app.dateApplied ?? today))
            }
            app.status = status
            app.history.append(StatusChange(status: status, date: today))
        }
        app.lastChecked = today
    }
}
