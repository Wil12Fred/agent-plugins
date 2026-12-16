#!/usr/bin/env bash
# Install an APK on one named device, and prove that it is there: the file on the device is compared
# with the one given. With no serial, or an empty one, adb picks whatever is connected, an emulator
# included, and says "Success" all the same.
#
#   install.sh SERIAL PACKAGE APK
set -eu
[[ $# -eq 3 && -n "$1" && -f "$3" ]] || { echo "usage: install.sh SERIAL PACKAGE APK (adb devices lists the serials)" >&2; exit 2; }
adb="${ANDROID_HOME:?set ANDROID_HOME}/platform-tools/adb"
"$adb" -s "$1" install -r "$3"
path="$("$adb" -s "$1" shell pm path "$2" | tr -d '\r' | sed -n '1s/package://p')"
there="$("$adb" -s "$1" shell md5sum "$path" | cut -d' ' -f1)"
[[ "$there" == "$(md5sum "$3" | cut -d' ' -f1)" ]] || { echo "install: the app on $1 is not the one given" >&2; exit 1; }
echo "$2 is on $1, the same file"
