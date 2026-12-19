# Internship Tracker for iPhone (early version)

A private, free tracker for internship applications. It is the phone companion to the desktop
Internship Analyzer: the same statuses, the same progress bar, the same four summary numbers.

## Privacy comes first

- **Stays on your phone.** Your applications are saved in the app's own private folder and nowhere else.
- **No account.** Nothing to sign up for, so there is no profile of you on anyone's server.
- **No internet use.** The app never connects to the internet. A test fails if networking code is ever added to the core.
- **No tracking, no ads.** No analytics and no third-party code.
- **Locked with your phone.** The file is encrypted while the phone is locked, and you can require Face ID or your passcode to open the app.
- **Delete in two taps.** Settings → **Delete all my data** erases every application and setting at once.

One thing to know: a phone backup (iCloud or computer) includes this app's data, like any app's.

## What works today

| Part | State |
|---|---|
| Rules and saving (`TrackerCore`) | 12 tests pass on a Mac: `cd ios/TrackerCore && swift test` |
| Screens (`InternshipTracker`) | Builds and runs in the iPhone 17 Pro simulator (iOS 26.3). Checked by hand on 2026-12-17: the list and summary tiles, adding an application, the detail page, changing status (progress bar and history update), the delete-one confirmation, the Settings page, editing an entry (adding a posting link), and data surviving a relaunch. Checked by hand on 2026-12-18 on a second simulator (iPhone 17, Xcode 27.3): the privacy page; Delete all my data (confirmation, then an empty list and no data file left in the app's folder); the Face ID lock (a wrong face is refused, the enrolled face opens the app). **Not checked:** anything on a real iPhone, and the passcode fallback of the lock. |

## Not included yet

Analyzing postings, the skills-gap report, saved résumé and posting files, and moving data between
the desktop and the phone.

## Run it

1. In Xcode: Settings → Components → install an **iOS** simulator.
2. Open `ios/InternshipTracker/InternshipTracker.xcodeproj` and press Run.
