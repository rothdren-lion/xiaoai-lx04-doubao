#!/bin/bash
# Install the built APK on the speaker and restore its config.
# Usage: ./scripts/deploy_speaker.sh <speaker-ip:5555> [apk] [config]
set -u
SERIAL="${1:-192.168.1.50:5555}"
APK="${2:-$(pwd)/android/build/screen/doubao-screen.apk}"
CONFIG="${3:-$(pwd)/secrets/service-config.json}"
PKG=local.lx04.doubao.screen
unset HTTP_PROXY HTTPS_PROXY
A="adb -s $SERIAL"

[ -f "$APK" ] || { echo "APK not found: $APK"; exit 1; }
[ -f "$CONFIG" ] || { echo "config not found: $CONFIG (copy secrets/service-config.json.example)"; exit 1; }

$A connect "$SERIAL" >/dev/null 2>&1
$A wait-for-device
echo "model: $($A shell getprop ro.product.model | tr -d '\r')  (expect LX04)"
[ "$($A shell getprop ro.product.model | tr -d '\r')" = "LX04" ] || { echo "not an LX04, aborting"; exit 1; }

$A shell "am force-stop $PKG; pm uninstall $PKG" >/dev/null 2>&1
$A install -r "$APK" | tail -1
UID_APP=$($A shell "dumpsys package $PKG | grep -m1 userId= | tr -dc 0-9")
echo "uid=$UID_APP"

# The app has to start once so it creates its own data dir and clears the
# permission review dialog; a freshly installed package is in the stopped state
# and refuses an explicit service start until then.
$A shell "input keyevent KEYCODE_WAKEUP" >/dev/null 2>&1
$A shell "am start -n $PKG/.ConversationActivity" >/dev/null 2>&1
sleep 4
for i in 1 2 3; do
  case "$($A shell 'dumpsys window | grep -m1 mCurrentFocus')" in
    *ReviewPermissionsActivity*) $A shell 'input tap 752 432'; sleep 3 ;;
    *) break ;;
  esac
done
$A shell "pm grant $PKG android.permission.RECORD_AUDIO"
$A shell "am force-stop $PKG"

$A push "$CONFIG" /data/local/tmp/service-config.json >/dev/null
$A shell "D=/data/data/$PKG/files; mkdir -p \$D; cp /data/local/tmp/service-config.json \$D/service-config.json; chown $UID_APP:$UID_APP \$D \$D/service-config.json; chmod 700 \$D; chmod 600 \$D/service-config.json; restorecon -R \$D"

$A shell "dumpsys deviceidle whitelist +$PKG >/dev/null; dumpsys deviceidle disable >/dev/null; settings put global wifi_sleep_policy 2; svc wifi enable"
$A shell "am start -n $PKG/.ConversationActivity" >/dev/null 2>&1
sleep 3
$A shell "am start-foreground-service --user 0 -n $PKG/.VoiceService" >/dev/null 2>&1
sleep 5
$A shell "dumpsys activity services $PKG | grep -m1 isForeground"
