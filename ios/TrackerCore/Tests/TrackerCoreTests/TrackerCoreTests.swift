import XCTest
@testable import TrackerCore

final class TrackerCoreTests: XCTestCase {
    let day = Date(timeIntervalSince1970: 1_797_000_000)

    func app(_ company: String, _ status: Status, role: String = "Intern", jobID: String = "") -> Application {
        Application(company: company, role: role, status: status, jobID: jobID)
    }

    func tempStorage() -> Storage {
        Storage(folder: FileManager.default.temporaryDirectory.appendingPathComponent("tracker-\(UUID().uuidString)"))
    }

    // ---------- the summary tiles ----------

    func testTilesCountAndFilterWithTheSameRule() {
        let apps = Status.allCases.map { app($0.rawValue, $0) }
        XCTAssertEqual(Tile.all.count(in: apps), 9)
        XCTAssertEqual(apps.filter(Tile.active.matches).map(\.status), [.submitted, .underReview, .assessment, .interview, .offer])
        XCTAssertEqual(apps.filter(Tile.progress.matches).map(\.status), [.assessment, .interview])
        XCTAssertEqual(apps.filter(Tile.offers.matches).map(\.status), [.offer])
        for tile in Tile.allCases { XCTAssertEqual(tile.count(in: apps), apps.filter(tile.matches).count) }
    }

    func testStatusWordsMatchTheDesktopTracker() {
        XCTAssertEqual(Status.allCases.map(\.rawValue),
                       ["draft", "submitted", "under_review", "assessment", "interview", "offer", "rejected", "withdrawn", "no_response"])
    }

    // ---------- the progress bar ----------

    func testOnlyStagesReallyReachedAreTicked() {
        var a = app("Acme", .submitted)
        a.history = [StatusChange(status: .submitted, date: day)]
        RulesHelper.move(&a, to: .interview, day)   // skipped "under review" and "assessment"
        let steps = TrackerRules.steps(for: a)
        XCTAssertEqual(steps.map(\.state), [.done, .todo, .todo, .done, .todo])
    }

    func testAddingStraightIntoALaterStageStillTicksSubmitted() {
        // Added on the phone as already "Under review": it must have been submitted first.
        let steps = TrackerRules.steps(for: app("Acme", .underReview))
        XCTAssertEqual(steps.map(\.state), [.done, .done, .todo, .todo, .todo])
        var rejected = app("Beta", .rejected)
        rejected.dateApplied = day  // applied, then turned down with nothing in between
        XCTAssertEqual(TrackerRules.steps(for: rejected), [Step(label: "Submitted", state: .stopped)])
        XCTAssertEqual(TrackerRules.steps(for: app("Gamma", .draft)).map(\.state), [.todo, .todo, .todo, .todo, .todo])
    }

    func testAnEndedApplicationStopsAtTheLastStageReached() {
        var a = app("Acme", .submitted)
        RulesHelper.move(&a, to: .assessment, day)
        RulesHelper.move(&a, to: .rejected, day)
        XCTAssertEqual(TrackerRules.steps(for: a), [
            Step(label: "Submitted", state: .done), Step(label: "Under review", state: .todo),
            Step(label: "Assessment", state: .stopped),
        ])
        XCTAssertEqual(TrackerRules.steps(for: app("Draftco", .withdrawn)), [Step(label: "Not submitted", state: .stopped)])
    }

    func testChangingStatusRecordsHistoryAndTheDayChecked() {
        var a = app("Acme", .submitted)
        TrackerRules.setStatus(.interview, on: &a, today: day)
        TrackerRules.setStatus(.interview, on: &a, today: day.addingTimeInterval(86_400))  // same status again
        XCTAssertEqual(a.history.map(\.status), [.submitted, .interview])  // the start is remembered too
        XCTAssertEqual(a.lastChecked, day.addingTimeInterval(86_400))
    }

    // ---------- checking what is typed ----------

    func testEmptyNamesAndUnsafeLinksAreRefused() {
        XCTAssertNotNil(TrackerRules.problem(with: app("  ", .draft)))
        XCTAssertNotNil(TrackerRules.problem(with: app("Acme", .draft, role: "")))
        var a = app("Acme", .draft)
        XCTAssertNil(TrackerRules.problem(with: a))
        for bad in ["javascript:alert(1)", "file:///etc/passwd", "acme.com/job", "https://"] {
            a.link = bad
            XCTAssertNil(a.safeLink, bad)
            XCTAssertNotNil(TrackerRules.problem(with: a), bad)
        }
        a.link = " https://example.com/job "
        XCTAssertEqual(a.safeLink?.host, "example.com")
        XCTAssertNil(TrackerRules.problem(with: a))
    }

    func testDuplicatesAreSpottedDespiteCapitalsAndSpaces() {
        let saved = [app("Acme", .submitted, jobID: "R-1"), app("Beta", .submitted)]
        XCTAssertNotNil(TrackerRules.duplicate(of: app(" acme ", .draft, role: "INTERN", jobID: "r-1"), in: saved))
        XCTAssertNotNil(TrackerRules.duplicate(of: app("Acme", .draft), in: saved))               // no ID given
        XCTAssertNil(TrackerRules.duplicate(of: app("Acme", .draft, jobID: "R-2"), in: saved))     // a different job
        XCTAssertNil(TrackerRules.duplicate(of: app("Acme", .draft, role: "Analyst"), in: saved))
        XCTAssertNil(TrackerRules.duplicate(of: saved[0], in: saved))                              // editing itself
    }

    // ---------- saving, loading and deleting ----------

    func testSavedApplicationsComeBackTheSame() throws {
        let storage = tempStorage()
        XCTAssertEqual(try storage.load(), [])  // first run: nothing yet, and no error
        var a = app("Acme", .submitted, jobID: "R-1")
        a.dateApplied = day; a.notes = "Line one\nLine two — ünïcode"; a.link = "https://example.com"
        TrackerRules.setStatus(.interview, on: &a, today: day)
        try storage.save([a, app("Beta", .draft)])
        XCTAssertEqual(try storage.load(), [a, try storage.load()[1]])
        XCTAssertEqual(try storage.load().map(\.company), ["Acme", "Beta"])
    }

    func testDeleteEverythingLeavesNothingBehind() throws {
        let storage = tempStorage()
        try storage.save([app("Acme", .submitted)])
        try Data("stray".utf8).write(to: storage.folder.appendingPathComponent("anything-else.tmp"))
        XCTAssertFalse(storage.isEmpty)
        try storage.deleteEverything()
        XCTAssertTrue(storage.isEmpty)
        XCTAssertFalse(FileManager.default.fileExists(atPath: storage.folder.path))
        XCTAssertEqual(try storage.load(), [])
        try storage.deleteEverything()  // deleting twice is not an error
    }

    func testADamagedFileIsReportedNotSilentlyReplaced() throws {
        let storage = tempStorage()
        try FileManager.default.createDirectory(at: storage.folder, withIntermediateDirectories: true)
        try Data("not json".utf8).write(to: storage.file)
        XCTAssertThrowsError(try storage.load())
        XCTAssertEqual(try String(contentsOf: storage.file, encoding: .utf8), "not json")  // left as it was
    }

    func testTheCoreNeverUsesTheNetwork() throws {
        // The privacy promise is "no network". This fails if networking code is ever added here.
        let sources = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("Sources")
        let files = try FileManager.default.subpathsOfDirectory(atPath: sources.path).filter { $0.hasSuffix(".swift") }
        XCTAssertFalse(files.isEmpty)
        for name in files {
            let text = try String(contentsOf: sources.appendingPathComponent(name), encoding: .utf8)
            for banned in ["URLSession", "import Network", "NWConnection", "CFNetwork", "WKWebView"] {
                XCTAssertFalse(text.contains(banned), "\(name) mentions \(banned)")
            }
        }
    }
}

enum RulesHelper {
    static func move(_ app: inout Application, to status: Status, _ day: Date) {
        TrackerRules.setStatus(status, on: &app, today: day)
    }
}
