#!/bin/bash
# Cron watchdog: keeps the voice service alive across reboots and crashes.
# crontab: */2 * * * * /path/to/scripts/watch_speaker.sh <speaker-ip>
set -u
unset HTTP_PROXY HTTPS_PROXY
SERIAL="${1:-192.168.1.50:5555}"
PKG=local.lx04.doubao.screen
LOG="${WATCH_LOG:-/tmp/xiaoai-watch.log}"
A="adb -s $SERIAL"
say() { echo "$(date '+%F %T') $*" >>"$LOG"; tail -n 200 "$LOG" >"$LOG.tmp" && mv "$LOG.tmp" "$LOG"; }
touch /tmp/xiaoai-watch.beat
online() { [ "$($A get-state 2>/dev/null | tr -d '\r')" = "device" ]; }

ok=0
for i in 1 2 3; do
  $A connect "$SERIAL" >/dev/null 2>&1
  if online; then ok=1; break; fi
  sleep 5
done
[ "$ok" = 1 ] || { say "offline"; exit 0; }

running() { $A shell "dumpsys activity services $PKG" 2>/dev/null | grep -q "isForeground=true"; }
running && exit 0

$A shell "input keyevent KEYCODE_WAKEUP" >/dev/null 2>&1
$A shell "am start -n $PKG/.ConversationActivity" >/dev/null 2>&1
sleep 3
$A shell "am start-foreground-service --user 0 -n $PKG/.VoiceService" >/dev/null 2>&1
sleep 3
running && say "restarted" || say "restart failed"
