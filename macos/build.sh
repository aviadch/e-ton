#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin="${PYTHON:-.venv/bin/python}"
mkdir -p build dist web/public
"$python_bin" macos/icon.py
iconutil -c icns build/E-Ton.iconset
"$python_bin" -m PyInstaller --noconfirm --clean --windowed --onedir \
  --name E-Ton --icon "$PWD/build/E-Ton.icns" --osx-bundle-identifier org.eton.reader \
  --specpath build --paths "$PWD" --add-data "$PWD/examples:examples" \
  "$PWD/macos/app.py"
codesign --verify --deep --strict dist/E-Ton.app
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
ditto dist/E-Ton.app "$stage/E-Ton.app"
ln -s /Applications "$stage/Applications"
hdiutil create -ov -format UDZO -volname E-Ton -srcfolder "$stage" web/public/E-Ton.dmg
"$python_bin" -m eton --home "$stage/sample" init --demo
"$python_bin" -m eton --home "$stage/sample" build
install -m 644 "$stage"/sample/editions/*/E-Ton.epub web/public/sample.epub
