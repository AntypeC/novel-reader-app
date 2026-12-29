#!/usr/bin/env python3
"""The one backend of the reader, on this computer only: http://localhost:8780/

It serves the offline app and answers everything the userscript and the app ask for:
  /__library/  books, audio and narration sent to the app      /__visual/  comic pictures and their text
  /__match/    comic scenes matched by meaning (comicmatch.py)
  /__yt/       YouTube captions and audio (yt-dlp)             /__tts/     Edge TTS (voice.py)
  /__ai/       AI backgrounds and passage pictures (images.py, needs backend.json)
  /__asr/      subtitles for videos without any (transcribe.py, Faster-Whisper)
  /__melo/     MeloTTS on the GPU (only with --melo, needs backend.json)
Options: --no-pictures (do not start ComfyUI and Ollama), --melo (also start MeloTTS; it competes for the GPU's memory),
--requests (also show every request the reader makes).
Nothing outside this computer can connect.
"""
import argparse, http.server, importlib.util, json, os, re, shutil, signal, socketserver, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request

import working

PORT = 8780
REQUESTS = False
# The parts that came from novel-tts. Each is optional: without its file or its Python packages only that part is off.
try:
    import voice
except ImportError:
    voice = None
try:
    import services
except ImportError:
    services = None
try:
    import transcribe
except ImportError:
    transcribe = None
try:
    import comicmatch
except ImportError:
    comicmatch = None
images = None  # images.py, once backend.json says where ComfyUI is
TTS = os.environ.get("CNR_TTS_URL")  # use this TTS server instead of voice.py (the tests' stand-in, for example)
MELO = "http://127.0.0.1:8766"
VOICE_POST = {"/__tts/tts-aligned": "/tts-aligned", "/__tts/tts": "/tts", "/__melo/tts": "/tts"}
MAX_POST = 500_000
MAX_MATCH = 4_000_000  # a comic chapter's words and the novel chapters around it
HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}

# The inbox: the userscript puts books, audio and narration in the "library" folder next to this file, and the app
# picks them up. Only these file kinds are accepted, and a sender must send the X-CNR-Library header, which a web
# page from another site cannot do without this server's permission (it never gives it).
LIBRARY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "library")
KINDS = (".cnrbook.json", ".cnrpanel.json", ".cnraudio", ".cnrnarr.json")
MAX_FILE = 600 * 1024 * 1024

# The companion pictures: a helper script on a comic website sends a chapter's strips here, and the reader shows them beside
# the text. Each chapter is a folder of numbered images and a meta.json, under visual/<set>/<chapter>/.
VISUAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "visual")
VISUAL_TYPES = {"webp": "image/webp", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif"}
MAX_STRIP = 40 * 1024 * 1024


# Reading the text off a chapter's strips (so the reader can link them to the novel by itself) runs in a separate program,
# ocr_chapter.py, one chapter at a time. The state of each job is kept here for the reader to ask about.
HERE = os.path.dirname(os.path.abspath(__file__))
OCR_JOBS = {}
OCR_LOCK = threading.Lock()


def ocr_engine():
    if os.environ.get("CNR_OCR_PYTHON") or os.environ.get("CNR_OCR_WORKER"):
        return "custom"
    if importlib.util.find_spec("rapidocr_onnxruntime"):
        return "rapidocr"
    if shutil.which("tesseract") and importlib.util.find_spec("pytesseract"):
        return "tesseract"
    return None


def ocr_read_with(folder):
    """The engine that produced the ocr.json of this chapter (written first in the file), or None."""
    try:
        with open(os.path.join(folder, "ocr.json"), "rb") as f:
            m = re.search(rb'"engine":\s*"([^"]*)"', f.read(300))
        return m.group(1).decode() if m else "unknown"
    except OSError:
        return None


def ocr_about(folder):
    try:
        with open(os.path.join(folder, "meta.json"), encoding="utf-8") as f:
            return str(json.load(f).get("title") or os.path.basename(folder))
    except (OSError, ValueError, AttributeError):
        return os.path.basename(folder)


def ocr_start(key, folder):
    with OCR_LOCK:
        job = OCR_JOBS.get(key)
        if job and job["state"] == "running":
            return job
        job = OCR_JOBS[key] = {"state": "running", "done": 0, "total": 0, "error": "", "engine": None}
    about = ocr_about(folder)

    def work():
        working.now("ocr:" + key, "ocr", "pages", about)
        try:
            command = [os.environ.get("CNR_OCR_PYTHON") or sys.executable, os.path.join(HERE, "ocr_chapter.py"), folder]
            if os.environ.get("CNR_OCR_WORKER"):
                command = [sys.executable, os.environ["CNR_OCR_WORKER"], folder]
            p = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            tail = []
            for line in p.stdout:
                line = line.strip()
                m = re.match(r"PROGRESS (\d+) (\d+)", line)
                if m:
                    job["done"], job["total"] = int(m.group(1)), int(m.group(2))
                    working.now("ocr:" + key, "ocr", "pages", about, job["done"], job["total"])
                elif line.startswith("DONE "):
                    job["engine"] = line[5:]
                elif line:
                    tail = (tail + [line])[-6:]
            code = p.wait()
            if code == 0:
                job["state"] = "done"
            else:
                job["state"] = "error"
                job["error"] = "noengine" if code == 3 else " | ".join(tail)[-400:] or "The reader of pictures stopped (%s)." % code
        except Exception as e:  # noqa: BLE001
            job["state"], job["error"] = "error", str(e)[:300]
        working.end("ocr:" + key, job["state"], job["error"] or "%d pages" % job["total"])
    threading.Thread(target=work, daemon=True).start()
    return job


# YouTube (3.34.0): captions and audio through yt-dlp, if it is installed (pip install yt-dlp). The reader asks for a
# video's details, its Chinese captions, or its audio; files are kept under youtube/<id>/ next to this file. Only the
# userscript and the app can ask (the X-CNR-Library header), and only for an 11-character YouTube id.
YOUTUBE = os.path.join(HERE, "youtube")
YT_ID = re.compile(r"[\w-]{11}")
YT_LIST = re.compile(r"[\w-]{10,64}")
YT_JOBS = {}
YT_LOCK = threading.Lock()


def ytdlp():
    exe = shutil.which("yt-dlp")
    if exe:
        return [exe]
    if importlib.util.find_spec("yt_dlp"):
        return [sys.executable, "-m", "yt_dlp"]
    return None


def yt_run(args, timeout=180):
    base = ytdlp()
    if not base:
        raise RuntimeError("noytdlp")
    p = subprocess.run(base + ["--no-warnings", "--no-progress"] + args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout or "yt-dlp failed").strip().splitlines()[-1][:300])
    return p.stdout


def yt_info(vid):
    return json.loads(yt_run(["-J", "--skip-download", "--no-playlist", "https://www.youtube.com/watch?v=" + vid]))


def yt_list(lid):
    data = json.loads(yt_run(["-J", "--flat-playlist", "https://www.youtube.com/playlist?list=" + lid], timeout=240))
    return {"title": data.get("title") or lid, "uploader": data.get("uploader") or data.get("channel") or "",
            "entries": [{"id": e.get("id"), "title": e.get("title") or "", "duration": e.get("duration") or 0}
                        for e in data.get("entries") or [] if e and YT_ID.fullmatch(str(e.get("id") or ""))]}


def yt_search(words):
    data = json.loads(yt_run(["-J", "--flat-playlist", "ytsearch8:" + words], timeout=120))
    return [{"id": e.get("id"), "title": e.get("title") or "", "uploader": e.get("channel") or e.get("uploader") or "", "duration": e.get("duration") or 0}
            for e in data.get("entries") or [] if e and YT_ID.fullmatch(str(e.get("id") or ""))]


def yt_pick_lang(info):
    """Chinese captions to use: made by people first (Traditional, then Simplified, then any), else YouTube's own
    speech recognition in the video's language (the "-orig" track, not a machine translation). (lang, automatic) or None."""
    def best(keys):
        order = lambda k: (0 if re.match(r"zh-(Hant|TW|HK|MO)", k, re.I) else 1 if re.match(r"zh-(Hans|CN|SG)", k, re.I) else 2, k)
        zh = sorted([k for k in keys if re.match(r"zh", k, re.I)], key=order)
        return zh[0] if zh else None
    manual = best((info.get("subtitles") or {}).keys())
    if manual:
        return manual, False
    auto = [k for k in (info.get("automatic_captions") or {}).keys() if re.match(r"zh.*-orig$", k, re.I)]
    if not auto and re.match(r"zh", str(info.get("language") or ""), re.I):
        auto = [k for k in (info.get("automatic_captions") or {}).keys() if k.lower() == str(info.get("language")).lower()]
    return (auto[0], True) if auto else None


def yt_cues(vid):
    folder = os.path.join(YOUTUBE, vid)
    cached = os.path.join(folder, "cues.json")
    if os.path.isfile(cached):
        with open(cached, "rb") as f:
            return json.loads(f.read())
    info = yt_info(vid)
    pick = yt_pick_lang(info)
    if not pick:
        raise RuntimeError("no Chinese captions")
    lang, auto = pick
    os.makedirs(folder, exist_ok=True)
    yt_run(["--skip-download", "--no-playlist", "--write-auto-subs" if auto else "--write-subs", "--sub-langs", lang, "--sub-format", "json3",
            "-o", os.path.join(folder, "subs.%(ext)s"), "https://www.youtube.com/watch?v=" + vid])
    files = [n for n in os.listdir(folder) if n.startswith("subs.") and n.endswith(".json3")]
    if not files:
        raise RuntimeError("the captions could not be saved")
    with open(os.path.join(folder, files[0]), "rb") as f:
        data = json.loads(f.read())
    cues = []
    for e in data.get("events") or []:
        if not e.get("segs") or "tStartMs" not in e:
            continue
        text = re.sub(r"\s*\n\s*", " ", "".join(s.get("utf8", "") for s in e["segs"])).strip()
        if text:
            cues.append({"from": e["tStartMs"] / 1000, "to": (e["tStartMs"] + e.get("dDurationMs", 2000)) / 1000, "text": text})
    cues.sort(key=lambda c: c["from"])
    if not cues:
        raise RuntimeError("empty captions")
    with open(cached, "wb") as f:
        f.write(json.dumps(cues, ensure_ascii=False).encode())
    return cues


def yt_audio_file(vid):
    folder = os.path.join(YOUTUBE, vid)
    if os.path.isdir(folder):
        for n in sorted(os.listdir(folder)):
            if n.startswith("audio.") and not n.endswith((".part", ".ytdl")):
                return os.path.join(folder, n)
    return None


def yt_audio_start(vid, show=True):
    with YT_LOCK:
        job = YT_JOBS.get(vid)
        if job and job["state"] == "running":
            return job
        if yt_audio_file(vid):
            job = YT_JOBS[vid] = {"state": "done", "percent": 100, "error": ""}
            return job
        job = YT_JOBS[vid] = {"state": "running", "percent": 0, "error": ""}

    def work():
        try:
            base = ytdlp()
            if not base:
                raise RuntimeError("noytdlp")
            if show:   # for a transcription, that job says it
                working.now("audio:" + vid, "audio", "audio", "YouTube " + vid)
            folder = os.path.join(YOUTUBE, vid)
            os.makedirs(folder, exist_ok=True)
            p = subprocess.Popen(base + ["--no-warnings", "--newline", "--no-playlist", "-f", "bestaudio[ext=m4a]/bestaudio", "-o", os.path.join(folder, "audio.%(ext)s"),
                                 "https://www.youtube.com/watch?v=" + vid], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            tail = []
            for line in p.stdout:
                m = re.search(r"\[download\]\s+([\d.]+)%", line)
                if m:
                    job["percent"] = float(m.group(1))
                    if show:
                        working.now("audio:" + vid, "audio", "audio", "YouTube " + vid, int(job["percent"]), 100)
                elif line.strip():
                    tail = (tail + [line.strip()])[-4:]
            if p.wait() != 0 or not yt_audio_file(vid):
                raise RuntimeError(" | ".join(tail)[-300:] or "yt-dlp stopped")
            job["state"], job["percent"] = "done", 100
        except Exception as e:  # noqa: BLE001
            job["state"], job["error"] = "error", str(e)[:300]
        working.end("audio:" + vid, job["state"], job["error"])
    threading.Thread(target=work, daemon=True).start()
    return job


def yt_audio_for_transcript(vid, progress, alive):
    """Saves a video's audio (or finds it saved) and returns the file."""
    job = yt_audio_start(vid, show=False)
    while job["state"] == "running" and alive():
        progress(job["percent"])
        time.sleep(0.5)
    if job["state"] == "error":
        raise RuntimeError(job["error"])
    return yt_audio_file(vid)


AUDIO_TYPES = {"wav": "audio/wav", "m4a": "audio/mp4", "mp4": "audio/mp4", "webm": "audio/webm", "opus": "audio/ogg", "mp3": "audio/mpeg"}


def visual_name(raw):
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", urllib.parse.unquote(raw or "")).strip(" .")[:80]
    return name or None


def visual_dir(set_name, chapter=None):
    a, b = visual_name(set_name), visual_name(chapter) if chapter is not None else ""
    if not a or b is None:
        return None
    return os.path.join(VISUAL, a, b) if chapter is not None else os.path.join(VISUAL, a)


def library_name(raw):
    name = os.path.basename(urllib.parse.unquote(raw or "")).strip()
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", name)[:150]
    return name if name and not name.startswith(".") and name.lower().endswith(KINDS) else None


NO_PICTURES = (503, b'{"error":"AI pictures are not set up: see backend.example.json"}', "application/json")


def voice_up():
    if not TTS:
        return bool(voice and voice.available())
    try:
        urllib.request.urlopen(TTS + "/", timeout=1.5)
    except urllib.error.HTTPError:
        pass  # it answered, which is all we need to know
    except Exception:  # noqa: BLE001
        return False
    return True


# Folders next to the launcher that are never served as files (hidden ones like .venv and .git neither).
PRIVATE = ("engines", "image_cache", "logs")


class Handler(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # Every request must be addressed to this computer. A website can point its own name at 127.0.0.1 (DNS rebinding); without this
    # its pages could then read the library as if it were theirs.
    def parse_request(self):
        if not super().parse_request():
            return False
        if self.headers.get("Host", "").lower() in HOSTS:
            return True
        self.close_connection = True  # a body, if any, is left unread
        self.send_error(403, "Use http://localhost:%d/" % PORT)
        return False

    def send_head(self):
        first = os.path.relpath(self.translate_path(self.path), HERE).split(os.sep)[0]
        if first.lower() in PRIVATE or (first.startswith(".") and first != "."):
            self.send_error(404)
            return None
        return super().send_head()

    # The window says what is being worked on (working.py). Requests that went well are only shown with --requests.
    def log_request(self, code="-", size="-"):
        if REQUESTS or (str(code).isdigit() and int(code) >= 400 and not getattr(self, "path", "").startswith(("/__tts/", "/__ai/", "/__asr/", "/__match/"))):
            self.log_message('"%s" %s', self.requestline, int(code) if str(code).isdigit() else code)

    def log_error(self, fmt, *args):
        pass  # the line of log_request says the same

    def log_message(self, fmt, *args):
        sys.stderr.write("%s  %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    def end_headers(self):
        self.send_header("X-CNR-Launcher", "1")  # tells the app's pages that the library folder exists
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    # Only this app's own pages and the userscript (sender_ok) may use the voice and the pictures: a web page from elsewhere cannot.
    def trusted(self):
        if self.headers.get("Host", "") not in HOSTS:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin.replace("http://", "") in HOSTS

    def reply(self, status, body=b"", ctype="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if status >= 400 and self.command == "POST":
            # The request's body may not have been read: do not reuse this connection for the next request.
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def send_range(self, full, ctype):
        size = os.path.getsize(full)
        m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        start, end = (int(m.group(1)), int(m.group(2)) if m.group(2) else size - 1) if m else (0, size - 1)
        end = min(end, size - 1)
        if start > end:
            return self.reply(416)
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if m:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()
        with open(full, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def sender_ok(self):
        return self.headers.get("Host", "") in HOSTS and self.headers.get("X-CNR-Library") == "1"

    def asr(self, path):
        """Transcription: ping, job, cues (GET); put, start, cancel (POST)."""
        if not self.sender_ok():
            return self.reply(403)
        if not transcribe:
            return self.reply(503, b'{"error":"noasr"}')
        send = lambda data, status=200: self.reply(status, json.dumps(data, ensure_ascii=False).encode())
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        one = lambda k: (query.get(k) or [""])[0]
        key, posting = one("key"), self.command == "POST"
        if path == "/__asr/ping":
            return send({"ready": transcribe.ready()})
        if not transcribe.KEY.fullmatch(key):
            return send({"error": "bad video name"}, 400)
        size = int(self.headers.get("Content-Length") or 0) if posting else 0
        if path == "/__asr/put" and posting:
            if not 0 < size <= MAX_STRIP or not re.fullmatch(r"\d{1,12}", one("offset")) or int(one("offset")) + size > MAX_FILE:
                return self.reply(413)
            good = transcribe.put(key, int(one("offset")), one("last") == "1", self.rfile.read, size)
            return send({"ok": good}, 200 if good else 409)
        if size:
            self.rfile.read(min(size, MAX_POST))
        if path == "/__asr/job" and not posting:
            return send(transcribe.job(key))
        if path == "/__asr/cues" and not posting:
            try:
                with open(transcribe.cues_file(key), "rb") as f:
                    return self.reply(200, b'{"cues":' + f.read() + b"}")
            except OSError:
                return self.reply(404)
        if path == "/__asr/start" and posting:
            return send(transcribe.ask(key, one("again") == "1"))
        if path == "/__asr/cancel" and posting:
            return send(transcribe.cancel(key))
        return self.reply(404)

    def matching(self, path):
        """Comic scenes and the novel, compared by meaning and by what is drawn. One job per comic chapter."""
        if not (self.trusted() or self.sender_ok()):
            return self.reply(403)
        size = int(self.headers.get("Content-Length") or 0) if self.command == "POST" else 0
        if size > MAX_MATCH:
            return self.reply(413)
        body = self.rfile.read(size) if size else b""
        if not comicmatch:
            return self.reply(503, b'{"state":"error","error":"comicmatch.py is missing"}')
        send = lambda data, status=200: self.reply(status, json.dumps(data, ensure_ascii=False).encode())
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        one = lambda k: (query.get(k) or [""])[0]
        folder = visual_dir(one("set"), one("chapter"))
        if not folder or not os.path.isfile(os.path.join(folder, "meta.json")):
            return send({"state": "error", "error": "This comic chapter is not on this computer."}, 400)
        if path == "/__match/job" and self.command == "GET":
            return send(comicmatch.job(folder))
        if path == "/__match/cancel" and self.command == "POST":
            return send(comicmatch.cancel(folder))
        if path == "/__match/start" and self.command == "POST":
            try:
                request = comicmatch.check(json.loads(body))
            except ValueError:
                request = None
            return send(comicmatch.ask(folder, folder, request)) if request else send({"state": "error", "error": "bad request"}, 400)
        return self.reply(404)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/__library/"):
            if not (self.trusted() or self.sender_ok()):
                return self.reply(403)
            if path == "/__library/ping":
                # Which Python runs the launcher and whether it can read pictures: the start script asks, to tell a launcher
                # started earlier without the picture reader from one with it.
                return self.reply(200, json.dumps({"ok": True, "app": "novel-reader", "python": sys.executable, "ocr": ocr_engine(), "voice": voice_up(), "pictures": bool(images), "transcripts": bool(transcribe and transcribe.ready())}).encode())
            if path == "/__library/now":   # what is being worked on, for the Activity panel
                return self.reply(200, json.dumps(working.state(), ensure_ascii=False).encode())
            if path == "/__library/list":
                rows = []
                if os.path.isdir(LIBRARY):
                    for name in sorted(os.listdir(LIBRARY)):
                        full = os.path.join(LIBRARY, name)
                        if os.path.isfile(full) and library_name(name):
                            rows.append({"name": name, "size": os.path.getsize(full), "time": int(os.path.getmtime(full))})
                return self.reply(200, json.dumps(rows).encode())
            if path.startswith("/__library/file/"):
                name = library_name(path[len("/__library/file/"):])
                full = name and os.path.join(LIBRARY, name)
                if not full or not os.path.isfile(full):
                    return self.reply(404)
                with open(full, "rb") as f:
                    return self.reply(200, f.read(), "application/octet-stream")
            return self.reply(404)
        if path.startswith("/__visual/"):
            if not (self.trusted() or self.sender_ok()):
                return self.reply(403)
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            one = lambda k: (query.get(k) or [""])[0]
            if path == "/__visual/list":
                sets = []
                if os.path.isdir(VISUAL):
                    for name in sorted(os.listdir(VISUAL)):
                        base = os.path.join(VISUAL, name)
                        chapters = []
                        for key in sorted(os.listdir(base)) if os.path.isdir(base) else []:
                            try:
                                with open(os.path.join(base, key, "meta.json"), encoding="utf-8") as f:
                                    meta = json.load(f)
                            except (OSError, ValueError):
                                continue
                            chapters.append({"key": key, "title": meta.get("title", key), "index": meta.get("index"), "count": meta.get("count", 0), "time": meta.get("time", 0), "ocr": ocr_read_with(os.path.join(base, key))})
                        if chapters:
                            sets.append({"set": name, "chapters": chapters})
                return self.reply(200, json.dumps(sets, ensure_ascii=False).encode())
            if path in ("/__visual/meta", "/__visual/ocr"):
                folder = visual_dir(one("set"), one("chapter"))
                try:
                    with open(os.path.join(folder, "meta.json" if path.endswith("meta") else "ocr.json"), "rb") as f:
                        return self.reply(200, f.read())
                except (OSError, TypeError):
                    return self.reply(404)
            if path == "/__visual/ocr-status":
                folder = visual_dir(one("set"), one("chapter"))
                if not folder or not os.path.isfile(os.path.join(folder, "meta.json")):
                    return self.reply(404)
                job = OCR_JOBS.get(folder)
                state = dict(job) if job else {"state": "idle", "done": 0, "total": 0, "error": "", "engine": None}
                state["available"] = ocr_engine()
                state["python"] = os.environ.get("CNR_OCR_PYTHON") or sys.executable
                state["ready"] = os.path.isfile(os.path.join(folder, "ocr.json"))
                state["have"] = ocr_read_with(folder)
                return self.reply(200, json.dumps(state).encode())
            if path.startswith("/__visual/img/"):
                parts = [urllib.parse.unquote(x) for x in path[len("/__visual/img/"):].split("/")]
                if len(parts) != 3 or not re.fullmatch(r"\d{1,5}\.(webp|jpe?g|png|gif)", parts[2]):
                    return self.reply(404)
                folder = visual_dir(parts[0], parts[1])
                full = folder and os.path.join(folder, parts[2])
                if not full or not os.path.isfile(full):
                    return self.reply(404)
                with open(full, "rb") as f:
                    return self.reply(200, f.read(), VISUAL_TYPES[parts[2].rsplit(".", 1)[1].lower()])
            return self.reply(404)
        if path.startswith("/__yt/"):
            if not self.sender_ok():
                return self.reply(403)
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            one = lambda k: (query.get(k) or [""])[0]
            vid = one("v")
            if path == "/__yt/ping":
                return self.reply(200, json.dumps({"ytdlp": bool(ytdlp())}).encode())
            try:
                if path == "/__yt/search":
                    words = one("q").strip()[:120]
                    return self.reply(200 if words else 400, json.dumps({"results": yt_search(words) if words else []}, ensure_ascii=False).encode())
                if path == "/__yt/list":
                    lid = one("list")
                    if not YT_LIST.fullmatch(lid):
                        return self.reply(400, b'{"error":"bad playlist id"}')
                    return self.reply(200, json.dumps(yt_list(lid), ensure_ascii=False).encode())
                if not YT_ID.fullmatch(vid):
                    return self.reply(400, b'{"error":"bad video id"}')
                if path == "/__yt/info":
                    info = yt_info(vid)
                    pick = yt_pick_lang(info)
                    return self.reply(200, json.dumps({"id": vid, "title": info.get("title") or vid, "uploader": info.get("uploader") or info.get("channel") or "",
                                                       "duration": info.get("duration") or 0, "captions": pick[0] if pick else None}, ensure_ascii=False).encode())
                if path == "/__yt/subs":
                    return self.reply(200, json.dumps({"cues": yt_cues(vid)}, ensure_ascii=False).encode())
                if path == "/__yt/job":
                    job = YT_JOBS.get(vid) or ({"state": "done", "percent": 100, "error": ""} if yt_audio_file(vid) else {"state": "idle", "percent": 0, "error": ""})
                    full = yt_audio_file(vid) if job["state"] == "done" else None
                    out = dict(job, size=os.path.getsize(full) if full else 0, mime=AUDIO_TYPES.get(full.rsplit(".", 1)[1].lower(), "audio/mp4") if full else "")
                    return self.reply(200, json.dumps(out).encode())
                if path == "/__yt/audio":
                    full = yt_audio_file(vid)
                    if not full:
                        return self.reply(404, b'{"error":"not downloaded yet"}')
                    return self.send_range(full, AUDIO_TYPES.get(full.rsplit(".", 1)[1].lower(), "audio/mp4"))
            except subprocess.TimeoutExpired:
                return self.reply(504, b'{"error":"yt-dlp took too long"}')
            except Exception as e:  # noqa: BLE001
                return self.reply(502, json.dumps({"error": str(e)[:300]}).encode())
            return self.reply(404)
        if path.startswith("/__asr/"):
            return self.asr(path)
        if path.startswith("/__match/"):
            return self.matching(path)
        if path == "/__tts/ping":
            if not (self.trusted() or self.sender_ok()):
                return self.reply(403)
            return self.reply(200, b'{"up":true}') if voice_up() else self.reply(502, b'{"up":false}')
        if path.startswith("/__ai/"):
            if not (self.trusted() or self.sender_ok()):
                return self.reply(403)
            if path == "/__ai/fonts":
                import images as fonts_only  # needs no setup
                return self.reply(*fonts_only.fonts())
            return self.reply(*(images.get(path[5:]) if images else NO_PICTURES))
        super().do_GET()

    def do_POST(self):
        path = self.path.split("?")[0]
        if path.startswith("/__library/"):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            name = library_name((query.get("name") or [""])[0])
            if not (self.sender_ok() or (self.trusted() and self.headers.get("X-CNR-Library") == "1")):
                return self.reply(403)
            if path == "/__library/done":  # the app took the file in: move it aside
                full = name and os.path.join(LIBRARY, name)
                if not full or not os.path.isfile(full):
                    return self.reply(404)
                os.makedirs(os.path.join(LIBRARY, "added"), exist_ok=True)
                os.replace(full, os.path.join(LIBRARY, "added", name))
                return self.reply(200, b'{"ok":true}')
            if path == "/__library/put":
                if not name:
                    return self.reply(400, b'{"error":"file name or kind not accepted"}')
                size = int(self.headers.get("Content-Length") or 0)
                if size <= 0 or size > MAX_FILE:
                    return self.reply(413)
                os.makedirs(LIBRARY, exist_ok=True)
                temp = os.path.join(LIBRARY, "." + name + ".part")
                # A big file arrives in pieces: offset says where this piece starts, last says it is the final one.
                offset = int((query.get("offset") or ["0"])[0] or 0)
                final = (query.get("last") or ["1"])[0] != "0"
                if offset != (os.path.getsize(temp) if os.path.exists(temp) else 0) and offset > 0:
                    self.rfile.read(size)
                    return self.reply(409, b'{"error":"piece out of order"}')
                left = size
                with open(temp, "ab" if offset > 0 else "wb") as f:
                    while left > 0:
                        chunk = self.rfile.read(min(1 << 20, left))
                        if not chunk:
                            break
                        f.write(chunk)
                        left -= len(chunk)
                if left:
                    os.remove(temp)
                    return self.reply(400, b'{"error":"upload was cut short"}')
                if final:
                    os.replace(temp, os.path.join(LIBRARY, name))
                return self.reply(200, b'{"ok":true}')
            return self.reply(404)
        if path == "/__yt/audio":  # start saving a video's audio; /__yt/job says how far it is
            if not self.sender_ok():
                return self.reply(403)
            size = int(self.headers.get("Content-Length") or 0)
            if size:
                self.rfile.read(size)
            vid = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("v") or [""])[0]
            if not YT_ID.fullmatch(vid):
                return self.reply(400, b'{"error":"bad video id"}')
            if not ytdlp():
                return self.reply(200, b'{"state":"error","error":"noytdlp"}')
            return self.reply(200, json.dumps(yt_audio_start(vid)).encode())
        if path.startswith("/__visual/"):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            one = lambda k: (query.get(k) or [""])[0]
            if not (self.sender_ok() or (self.trusted() and self.headers.get("X-CNR-Library") == "1")):
                return self.reply(403)
            folder = visual_dir(one("set"), one("chapter"))
            size = int(self.headers.get("Content-Length") or 0)
            if path == "/__visual/ocr":  # start reading the chapter's pictures
                if size:
                    self.rfile.read(size)
                if not folder or not os.path.isfile(os.path.join(folder, "meta.json")):
                    return self.reply(404)
                if not ocr_engine():
                    return self.reply(200, json.dumps({"state": "error", "error": "noengine", "available": None}).encode())
                return self.reply(200, json.dumps(ocr_start(folder, folder)).encode())
            if not folder or size <= 0 or size > MAX_STRIP:
                return self.reply(400, b'{"error":"set, chapter or size not accepted"}')
            body = self.rfile.read(size)
            if path == "/__visual/put":
                n, ext = one("n"), one("ext").lower()
                if not re.fullmatch(r"\d{1,5}", n) or ext not in VISUAL_TYPES:
                    return self.reply(400, b'{"error":"bad strip number or type"}')
                os.makedirs(folder, exist_ok=True)
                with open(os.path.join(folder, "%04d.%s" % (int(n), ext)), "wb") as f:
                    f.write(body)
                return self.reply(200, b'{"ok":true}')
            if path == "/__visual/meta":  # sent last: the chapter appears in the list only once it is complete
                try:
                    meta = json.loads(body)
                    if not isinstance(meta, dict) or not isinstance(meta.get("files"), list) or not isinstance(meta.get("sizes"), list):
                        raise ValueError
                except ValueError:
                    return self.reply(400, b'{"error":"meta not accepted"}')
                os.makedirs(folder, exist_ok=True)
                for name in os.listdir(folder):  # strips of an earlier, longer send
                    if name != "meta.json" and name not in meta["files"]:
                        os.remove(os.path.join(folder, name))
                with open(os.path.join(folder, "meta.json"), "wb") as f:
                    f.write(json.dumps(meta, ensure_ascii=False).encode())
                return self.reply(200, b'{"ok":true}')
            return self.reply(404)
        if path.startswith("/__asr/"):
            return self.asr(path)
        if path.startswith("/__match/"):
            return self.matching(path)
        target = VOICE_POST.get(path)
        if not target and not path.startswith("/__ai/"):
            return self.reply(404)
        if not (self.trusted() or self.sender_ok()):
            return self.reply(403)
        size = int(self.headers.get("Content-Length") or 0)
        if size > MAX_POST:
            return self.reply(413)
        body = self.rfile.read(size)
        if path.startswith("/__ai/"):
            return self.reply(*(images.post(path[5:], body) if images else NO_PICTURES))
        server = MELO if path.startswith("/__melo/") else TTS
        if not server:
            return self.reply(*(voice.speak(body, path.endswith("-aligned")) if voice else (503, b'{"error":"voice.py is missing"}', "application/json")))
        request = urllib.request.Request(server + target, data=body, method="POST", headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=90) as r:
                return self.reply(r.status, r.read(), r.headers.get("Content-Type", "application/octet-stream"))
        except urllib.error.HTTPError as e:
            return self.reply(e.code, e.read() or b"{}")
        except Exception as e:
            return self.reply(502, ('{"error":"%s"}' % str(e).replace('"', "'")).encode())


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # a page that was closed halfway is no error
            super().handle_error(request, client_address)


def main():
    global images, REQUESTS
    parser = argparse.ArgumentParser(description="The reader's backend and offline app")
    parser.add_argument("--no-pictures", action="store_true", help="do not start ComfyUI and Ollama")
    parser.add_argument("--melo", action="store_true", help="also start MeloTTS (competes for the GPU's memory)")
    parser.add_argument("--requests", action="store_true", help="also show every request the reader makes")
    args = parser.parse_args()
    REQUESTS = args.requests
    os.chdir(HERE)
    server = Server(("127.0.0.1", PORT), Handler)  # first: if the port is taken, nothing else is started
    conf = services.config() if services else {}
    if conf.get("comfyui") and not args.no_pictures:
        import images as pictures
        pictures.start(conf.get("image_cache") or os.path.join(HERE, "image_cache"), conf.get("comfyui"))
        images = pictures

    if transcribe:
        transcribe.start(conf, yt_audio_for_transcript)
    if comicmatch:
        comicmatch.start()

    def leave(*_):
        raise KeyboardInterrupt
    for name in ("SIGTERM", "SIGHUP"):  # a closed terminal must not leave ComfyUI running
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), leave)
    try:
        if services:
            services.start(conf, not args.no_pictures, args.melo)
        if not voice_up():
            print("Voice: off (pip install edge-tts opencc, in this Python: %s)" % sys.executable, flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if transcribe:
            transcribe.stop()
        if services:
            services.stop()


if __name__ == "__main__":
    main()
