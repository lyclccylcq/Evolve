#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/evolve-ios.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
plutil -lint Evolve.xcodeproj/project.pbxproj Evolve/Info.plist Widget/Info.plist Evolve/PrivacyInfo.xcprivacy
swiftc -module-cache-path "$tmp/cache" -parse-as-library -swift-version 5 Evolve/Core/*.swift Tests/Checks.swift -o "$tmp/checks"
"$tmp/checks" "$@"
