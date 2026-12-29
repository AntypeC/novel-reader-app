#!/data/data/com.termux/files/usr/bin/bash
# The novel reader on an Android phone, inside Termux: the app and the Edge voice at http://localhost:8780/
# Run it with:  bash start-android.sh      Stop it with Ctrl+C.
cd "$(dirname "$0")" || exit 1
command -v python >/dev/null || pkg install -y python || exit 1
# A newer version, if this folder came from GitHub and there is a connection.
if [ -z "$CNR_NO_UPDATE" ] && [ -d .git ] && command -v git >/dev/null; then timeout 25 git pull -q --ff-only 2>/dev/null && echo "The app is up to date." || echo "Could not look for updates; starting what is here."; fi
if ! python -c 'import edge_tts' 2>/dev/null; then
  echo "Installing the Edge voice (once)…"
  # Plain Python versions of its parts: nothing has to be compiled on the phone.
  export AIOHTTP_NO_EXTENSIONS=1 MULTIDICT_NO_EXTENSIONS=1 YARL_NO_EXTENSIONS=1 FROZENLIST_NO_EXTENSIONS=1 PROPCACHE_NO_EXTENSIONS=1
  python -m pip install edge-tts || echo "The voice could not be installed. The app still opens; saved narration still plays."
fi
command -v termux-wake-lock >/dev/null && termux-wake-lock # so Android does not stop it while the screen is off
trap 'command -v termux-wake-unlock >/dev/null && termux-wake-unlock' EXIT
echo "Novel reader: http://localhost:8780/   (leave Termux running for the Edge voice)"
command -v termux-open-url >/dev/null && ( sleep 2; termux-open-url http://localhost:8780/ ) &
python reader_launcher.py --no-pictures
