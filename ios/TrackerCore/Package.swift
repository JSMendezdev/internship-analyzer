// swift-tools-version: 5.9
// TrackerCore holds every rule and all saving/loading for the iPhone app, with no screens in it.
// Keeping it separate means it can be tested on a Mac with `swift test`, no iPhone needed.
import PackageDescription

let package = Package(
    name: "TrackerCore",
    platforms: [.iOS(.v17), .macOS(.v13)],
    products: [.library(name: "TrackerCore", targets: ["TrackerCore"])],
    targets: [
        .target(name: "TrackerCore"),
        .testTarget(name: "TrackerCoreTests", dependencies: ["TrackerCore"]),
    ]
)
