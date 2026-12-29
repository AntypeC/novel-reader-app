#!/data/data/com.termux/files/usr/bin/bash
# The novel reader on an Android phone, inside Termux: the app and the Edge voice at http://localhost:8780/
# Run it with:  bash start-android.sh      Stop it with Ctrl+C.
cd "$(dirname "$0")" || exit 1
command -v python >/dev/null || pkg install -y python || exit 1
# A newer version, if this folder came from GitHub and there is a connection. It is used at once.
if [ -z "$CNR_NO_UPDATE" ] && [ -d .git ] && command -v git >/dev/null; then
  echo "Looking for updates..."; was=$(git rev-parse HEAD 2>/dev/null)
  if timeout 60 git pull -q --ff-only 2>/dev/null; then
    [ "$was" = "$(git rev-parse HEAD)" ] || { echo "Updated."; CNR_NO_UPDATE=1 exec bash start-android.sh; }
  else echo "Could not look for updates; starting what is here."; fi
fi
case "$PREFIX" in *com.termux*) pkill -f reader_launcher.py && sleep 1 ;; esac # an earlier start that still runs, in Termux only
command -v termux-wake-lock >/dev/null && termux-wake-lock # so Android does not stop it while the screen is off
trap 'command -v termux-wake-unlock >/dev/null && termux-wake-unlock' EXIT
echo "Trying the voice..."
python -c 'import voice; print(voice.check())' || echo "VOICE: NOT WORKING - Python could not start it"
echo "Novel reader: http://localhost:8780/   (leave Termux running for the Edge voice)"
command -v termux-open-url >/dev/null && ( sleep 2; termux-open-url http://localhost:8780/ ) &
python reader_launcher.py --no-pictures
