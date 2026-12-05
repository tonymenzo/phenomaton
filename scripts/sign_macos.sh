#!/usr/bin/env bash
# Build, sign and notarize the macOS application, and package it as a disk image.
#
#   scripts/sign_macos.sh [output directory]      (default: build/)
#
# Needs, on this Mac: a "Developer ID Application" certificate in the Keychain
# (with Apple's "Developer ID Certification Authority" intermediate), and
# notarization credentials saved once with
#   xcrun notarytool store-credentials phenomaton --apple-id <id> --team-id <team>
# Nothing identifying is read from or written to the repository: the
# certificate is found in the Keychain, and the credentials by profile name.
#
#   NOTARY_PROFILE     the saved profile's name          (phenomaton)
#   SIGNING_IDENTITY   a certificate's SHA-1, to choose  (the first Developer ID Application found)
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
out="${1:-${repo}/build}"
profile="${NOTARY_PROFILE:-phenomaton}"
version="$(sed -n 's/^version: *//p' "${repo}/toolkit.yaml" | head -n 1)"
[[ "${version}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "sign_macos.sh: no version in toolkit.yaml" >&2; exit 1; }

identity="${SIGNING_IDENTITY:-$(security find-identity -v -p codesigning \
  | sed -nE 's/^ *[0-9]+\) ([0-9A-F]{40}) "Developer ID Application: .*"$/\1/p' | head -n 1)}"
[[ "${identity}" =~ ^[0-9A-F]{40}$ ]] \
  || { echo "sign_macos.sh: no valid Developer ID Application certificate in the Keychain" >&2; exit 1; }
xcrun notarytool history --keychain-profile "${profile}" >/dev/null 2>&1 \
  || { echo "sign_macos.sh: no notarization profile named ${profile} (xcrun notarytool store-credentials)" >&2; exit 1; }

notarize() {    # notarize <file to submit> <file to staple>
  local status
  status="$(xcrun notarytool submit "$1" --keychain-profile "${profile}" --wait 2>&1 | sed -n 's/^ *status: *//p' | tail -n 1)"
  [[ "${status}" == Accepted ]] || { echo "sign_macos.sh: notarization of $(basename "$1") ended as ${status:-unknown}" >&2; exit 1; }
  xcrun stapler staple "$2" >/dev/null
}

(cd "${repo}/app" && npm install --no-fund --no-audit >/dev/null && APPLE_SIGNING_IDENTITY="${identity}" npx tauri build --bundles app)
app="${repo}/app/src-tauri/target/release/bundle/macos/Phenomaton.app"
codesign --verify --deep --strict "${app}"
# The application's version is toolkit.yaml's (app/src-tauri/build.rs stops the build otherwise);
# the disk image is named with it, so what was built must say the same.
built="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "${app}/Contents/Info.plist")"
[[ "${built}" == "${version}" ]] \
  || { echo "sign_macos.sh: the application says version ${built}, toolkit.yaml says ${version}" >&2; exit 1; }

work="$(mktemp -d)"; trap 'rm -rf "${work}"' EXIT
ditto -c -k --keepParent "${app}" "${work}/Phenomaton.zip"
notarize "${work}/Phenomaton.zip" "${app}"

mkdir -p "${work}/dmg" "${out}"
cp -R "${app}" "${work}/dmg/"
ln -s /Applications "${work}/dmg/Applications"
dmg="${out}/Phenomaton-${version}-$(uname -m).dmg"
hdiutil create -volname Phenomaton -srcfolder "${work}/dmg" -ov -format UDZO "${dmg}" >/dev/null
codesign --sign "${identity}" --timestamp "${dmg}"
notarize "${dmg}" "${dmg}"

spctl -a --type execute "${app}"
spctl -a --type open --context context:primary-signature "${dmg}"
echo "wrote ${dmg}"
shasum -a 256 "${dmg}"
