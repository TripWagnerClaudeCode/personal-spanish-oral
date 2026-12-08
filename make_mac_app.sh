#!/usr/bin/env bash
# Builds ~/Applications/Spanish Practice.app and keeps it in the Dock, so the
# practice window opens with one click (no Terminal window). Run after
# ./setup_mac.sh; run it again if you move this folder.
#
# The app is a tiny launcher that starts .venv/bin/python gui.py and waits for
# it. Because the launcher stays running, macOS asks for the microphone on
# behalf of "Spanish Practice" (its Info.plist says why) instead of Terminal.
set -euo pipefail
cd "$(dirname "$0")"
REPO="$(pwd)"
NAME="Spanish Practice"
APP="$HOME/Applications/$NAME.app"
BUNDLE_ID="local.spanish-oral.practice"

[ "$(uname -s)" = "Darwin" ] || { echo "This script is for macOS."; exit 1; }
[ -x .venv/bin/python ] || { echo "Run ./setup_mac.sh first."; exit 1; }
command -v swiftc >/dev/null || { echo "Needs the Xcode command line tools: xcode-select --install"; exit 1; }

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
# The folder path goes into Info.plist (XML): escape & < > in it.
REPO_XML="$(.venv/bin/python -c 'import sys; from xml.sax.saxutils import escape; print(escape(sys.argv[1]))' "$REPO")"

echo "== Launcher"
cat > "$tmp/main.swift" <<'SWIFT'
import AppKit

final class Launcher: NSObject, NSApplicationDelegate {
    var child: Process?

    func fail(_ title: String, _ text: String) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        alert.runModal()
        NSApp.terminate(nil)
    }

    func applicationDidFinishLaunching(_ note: Notification) {
        let repo = Bundle.main.object(forInfoDictionaryKey: "SpanishOralRepo") as? String ?? ""
        let fm = FileManager.default
        guard fm.isExecutableFile(atPath: repo + "/.venv/bin/python") else {
            return fail("Spanish Practice is not set up",
                        "Run ./setup_mac.sh in \(repo), then ./make_mac_app.sh.")
        }
        // Python started under this name, so the menu bar says Spanish Practice, not python.
        let named = repo + "/.venv/bin/Spanish Practice"
        try? fm.removeItem(atPath: named)
        try? fm.createSymbolicLink(atPath: named, withDestinationPath: "python")
        let logs = fm.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs")
        try? fm.createDirectory(at: logs, withIntermediateDirectories: true)
        let logURL = logs.appendingPathComponent("Spanish Practice.log")
        fm.createFile(atPath: logURL.path, contents: nil)
        let p = Process()
        p.executableURL = URL(fileURLWithPath: named)
        p.arguments = ["gui.py"]
        p.currentDirectoryURL = URL(fileURLWithPath: repo)
        if let log = try? FileHandle(forWritingTo: logURL) {
            p.standardOutput = log
            p.standardError = log
        }
        p.terminationHandler = { _ in DispatchQueue.main.async { NSApp.terminate(nil) } }
        do {
            try p.run()
            child = p
        } catch {
            fail("Spanish Practice could not start", "\(error.localizedDescription)\nLog: \(logURL.path)")
        }
    }

    // Clicking the Dock icon again brings the open window to the front.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if let pid = child?.processIdentifier {
            NSRunningApplication(processIdentifier: pid)?.activate()
        }
        return false
    }
}

let app = NSApplication.shared
let launcher = Launcher()
app.delegate = launcher
app.run()
SWIFT
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
swiftc -O -o "$APP/Contents/MacOS/$NAME" "$tmp/main.swift"

echo "== Icon"
mkdir "$tmp/AppIcon.iconset"
for s in 16 32 128 256 512; do
  sips -z $s $s assets/icon.png --out "$tmp/AppIcon.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) assets/icon.png --out "$tmp/AppIcon.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$tmp/AppIcon.iconset" -o "$APP/Contents/Resources/AppIcon.icns"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>$NAME</string>
  <key>CFBundleDisplayName</key><string>$NAME</string>
  <key>CFBundleIdentifier</key><string>$BUNDLE_ID</string>
  <key>CFBundleExecutable</key><string>$NAME</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <!-- the launcher has no window of its own; the practice window has the Dock icon -->
  <key>LSUIElement</key><true/>
  <key>NSMicrophoneUsageDescription</key>
  <string>Spanish Practice listens while you say your lines so it can score them. Nothing leaves this Mac.</string>
  <key>SpanishOralRepo</key><string>$REPO_XML</string>
</dict>
</plist>
PLIST

echo "== Signing"
# Ad hoc by default: it works, but macOS may ask again for the microphone
# after each rebuild (just allow it again). To keep the permission across
# rebuilds, set SPANISH_SIGNING_IDENTITY to the name of a code-signing
# certificate in your keychain (see: security find-identity -p codesigning).
IDENTITY="${SPANISH_SIGNING_IDENTITY:-}"
codesign --force --sign "${IDENTITY:--}" --identifier "$BUNDLE_ID" "$APP"
if [ -n "$IDENTITY" ]; then
  echo "   signed with: $IDENTITY"
else
  echo "   signed ad hoc (set SPANISH_SIGNING_IDENTITY to sign with your own certificate)."
  echo "   After a rebuild, macOS may ask again to let Spanish Practice use the microphone."
fi

echo "== Dock"
URL="file://$(.venv/bin/python -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$APP")/"
# Read first, then search: with pipefail, "defaults | grep -q" can fail when grep
# stops reading early, and the app would be added to the Dock twice.
dock="$(defaults read com.apple.dock persistent-apps 2>/dev/null || true)"
if grep -qF -- "$URL" <<<"$dock"; then
  echo "   already in the Dock"
else
  defaults write com.apple.dock persistent-apps -array-add \
    "<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>$URL</string><key>_CFURLStringType</key><integer>15</integer></dict></dict></dict>"
  killall Dock
  echo "   added (Dock restarted)"
fi

echo
echo "Done: click Spanish Practice in the Dock (also in Launchpad and Spotlight)."
echo "The first time you start a conversation, macOS asks to let Spanish Practice"
echo "use the microphone: allow it."
