#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
py=../.macbuild/bin/python
"$py" -IBS prepare.py
version=$(plutil -extract version raw app.json)
work=$(mktemp -d)
export PYINSTALLER_CONFIG_DIR="$work/cache"
"$py" -m PyInstaller --workpath "$work/build" --specpath "$work" --distpath "$work/dist" -y --windowed --name Ablate --icon "$PWD/macos/icon.icns" "$PWD/macos/start.py"
mkdir -p "$work/root" dist
bundle="$work/root/Ablate.app"
mv "$work/dist/Ablate.app" "$bundle"
res="$bundle/Contents/Resources"
cp macos/Info.plist "$bundle/Contents/"
for key in CFBundleVersion CFBundleShortVersionString; do
    plutil -replace "$key" -string "$version" "$bundle/Contents/Info.plist"
done
cp macos/{desktop_mac.py,python.tar.gz,qt-mac.txt} app.py app.json requirements.txt icon.ico LICENSE "$res/"
bridge="$bundle/Contents/Frameworks/AblateTrackpad.dylib"
xcrun clang -arch arm64 -mmacosx-version-min=14.0 -fobjc-arc -dynamiclib -framework AppKit \
    -install_name @rpath/AblateTrackpad.dylib -o "$bridge" macos/trackpad.m
codesign --force --sign - "$bridge"
rsync -a --chmod=Fa+r,Da+rx --exclude scientific_core-0.2.1b5-py3-none-any.whl --exclude __pycache__ --exclude '*.pyc' --exclude .DS_Store laicp launcher desktop_plugins vendor "$res/"
codesign --force --sign - "$bundle"
codesign --verify --deep --strict "$bundle"
export QT_QPA_PLATFORM=offscreen
ABLATE_SCI_ROOT="$work/clean/Sci" "$bundle/Contents/MacOS/Ablate" --smoke-test
mkdir -p "$work/shared"
ln -s "$HOME/Library/Application Support/Sci/env" "$work/shared/env"
ABLATE_SCI_ROOT="$work/shared" "$bundle/Contents/MacOS/Ablate" --smoke-test
pkgbuild --analyze --root "$work/root" "$work/c.plist"
plutil -replace 0.BundleIsRelocatable -bool NO "$work/c.plist"
plutil -replace 0.BundleOverwriteAction -string upgrade "$work/c.plist"
pkgbuild --root "$work/root" --component-plist "$work/c.plist" --identifier org.abkuznetsov.ablate.pkg --version "$version" --install-location /Applications "$work/Ablate.pkg"
mkdir "$work/config"
for mode in qt tk; do
    echo "$mode" > "$work/config/default-shell"
    pkgbuild --root "$work/config" --identifier "org.abkuznetsov.ablate.$mode" --version "$version" --install-location "/Library/Application Support/Ablate" "$work/$mode.pkg"
done
pkg="Ablate-$version-macOS-arm64.pkg"
productbuild --distribution macos/installer.xml --package-path "$work" "dist/$pkg"
cd dist
shasum -a 256 "$pkg" > "$pkg.sha256"
