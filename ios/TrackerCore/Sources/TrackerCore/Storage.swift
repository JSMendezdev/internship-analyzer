import Foundation

/// Saves and loads the applications as one file inside the app's own private folder.
/// Nothing here talks to the network: the data exists in this one place only.
public struct Storage: Sendable {
    public let folder: URL
    public var file: URL { folder.appendingPathComponent("applications.json") }

    public init(folder: URL) { self.folder = folder }

    /// The app's private folder on this device.
    public static func onDevice() throws -> Storage {
        let base = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask,
                                               appropriateFor: nil, create: true)
        return Storage(folder: base.appendingPathComponent("Tracker", isDirectory: true))
    }

    public func load() throws -> [Application] {
        guard FileManager.default.fileExists(atPath: file.path) else { return [] }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode([Application].self, from: Data(contentsOf: file))
    }

    public func save(_ apps: [Application]) throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        var options: Data.WritingOptions = [.atomic]  // written fully or not at all
        #if os(iOS)
        options.insert(.completeFileProtection)       // encrypted while the phone is locked
        #endif
        try encoder.encode(apps).write(to: file, options: options)
    }

    /// Deletes everything the app has saved. After this, `load()` returns an empty list.
    public func deleteEverything() throws {
        if FileManager.default.fileExists(atPath: folder.path) {
            try FileManager.default.removeItem(at: folder)
        }
    }

    /// True when nothing of the user's is left on the device.
    public var isEmpty: Bool { !FileManager.default.fileExists(atPath: folder.path) }
}
