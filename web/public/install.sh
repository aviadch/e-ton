#!/bin/bash
# E-Ton installer for Apple Silicon Macs.
#   curl -fsSL https://e-ton.netlify.app/install.sh | bash
#
# Downloads the same E-Ton.dmg offered on the website, checks that the app inside is
# intact and copies it to Applications. A new reader then answers a few questions right
# here. After an update the app opens instead. It never uses sudo and does not change any
# macOS security setting. Pass a folder to install somewhere else:
#   curl -fsSL https://e-ton.netlify.app/install.sh | bash -s -- ~/Applications
set -euo pipefail

work=""
app=""

die() {
  printf '\n%s\n' "$1" >&2
  exit 1
}

cleanup() {
  [ -n "$work" ] || return 0
  # Put the previous version back if the swap did not finish.
  if [ -e "$work/old.app" ] && [ ! -e "$app" ]; then
    mv "$work/old.app" "$app" || return 0
  fi
  hdiutil detach -quiet -force "$work/image" 2>/dev/null || true
  rm -rf "$work"
}

# Everything runs from main, so a download cut off midway executes nothing.
main() {
  local folder
  [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ] ||
    die "ההתקנה מתאימה רק למחשבי Mac עם Apple Silicon."

  if [ $# -gt 0 ]; then
    folder=$1
  elif [ -d "$HOME/Applications/E-Ton.app" ] || [ ! -w /Applications ]; then
    folder=$HOME/Applications
  else
    folder=/Applications
  fi
  app=$folder/E-Ton.app
  mkdir -p "$folder"
  if pgrep -f "^$app/Contents/MacOS/E-Ton" >/dev/null; then
    die "עיתון פתוח כרגע. סגרו את היישום והריצו את הפקודה שוב."
  fi

  # Work beside the destination so the final rename stays on one disk.
  work=$(mktemp -d "$folder/.e-ton-install.XXXXXX")
  trap cleanup EXIT
  mkdir "$work/image"

  echo "מורידים את עיתון…"
  curl -fL --progress-bar -o "$work/E-Ton.dmg" https://e-ton.netlify.app/E-Ton.dmg ||
    die "ההורדה נכשלה. בדקו את החיבור לרשת ונסו שוב."

  echo "בודקים ומתקינים…"
  hdiutil attach -quiet -nobrowse -readonly -mountpoint "$work/image" "$work/E-Ton.dmg" ||
    die "קובץ ההתקנה פגום. נסו שוב."
  ditto "$work/image/E-Ton.app" "$work/new.app"
  codesign --verify --deep --strict "$work/new.app" 2>/dev/null ||
    die "קובץ ההתקנה פגום. נסו שוב."

  if [ -e "$app" ]; then
    mv "$app" "$work/old.app" ||
      die "אין הרשאה להחליף את הגרסה הקיימת. מחקו אותה מתיקיית היישומים ונסו שוב."
  fi
  mv "$work/new.app" "$app" || die "ההתקנה נכשלה. נסו שוב."

  if [ ! -f "$HOME/.e-ton/profile.json" ] && [ -t 1 ]; then
    echo "עיתון הותקן."
    cleanup
    # Standard input is this script when piped from curl, so read from the terminal.
    exec "$app/Contents/MacOS/E-Ton" setup <&1
  fi

  echo "עיתון הותקן ונפתח."
  if [ ! -f "$HOME/.e-ton/profile.json" ]; then
    # Names and links sit on their own lines to stay readable beside Hebrew.
    printf '\n%s\n%s\n' "נשאר שלב אחד: בחרו ביישום את קובץ ההגדרות שהורדתם מהאתר:" "E-Ton.settings.json"
    printf '\n%s\n%s\n\n' "אין לכם קובץ? יוצרים אותו כאן:" "https://e-ton.netlify.app/settings"
  fi
  echo "אפשר לסגור את החלון הזה."
  open "$app"
}

main "$@"
