"""Edge TTS inside the launcher (it was novel-tts/server.py on port 8765).

Needs edge-tts in the Python that runs the launcher. Without it the launcher still works; only the voice is off.
opencc turns the text into Simplified characters for the voice. Without it (it is hard to install on Android) the app's own conversion is used.
"""
import asyncio, base64, functools, importlib.util, json, os, ssl, sys, threading, traceback

# On a phone nothing has to be installed: voice-parts.zip holds edge-tts and what it needs, in plain Python (tools/make-voice-parts.py).
PARTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice-parts.zip")
if os.path.isfile(PARTS):
    sys.path.insert(0, PARTS)
    for part in ("AIOHTTP", "MULTIDICT", "YARL", "FROZENLIST", "PROPCACHE"):
        os.environ[part + "_NO_EXTENSIONS"] = "1"

VOICES = {"zh-CN-YunxiNeural", "zh-CN-YunjianNeural", "zh-CN-XiaoxiaoNeural", "zh-TW-YunJheNeural"}
MAX_TEXT = 2500


def available():
    return bool(importlib.util.find_spec("edge_tts"))


@functools.lru_cache(maxsize=1)
def converter():
    try:
        from opencc import OpenCC
    except Exception:  # noqa: BLE001  not there, or broken
        return None
    for name in ("t2s.json", "t2s"):  # opencc-python-reimplemented adds ".json" itself
        try:
            made = OpenCC(name)
            if made.convert("門") == "门":
                return made
        except Exception:  # noqa: BLE001
            pass
    return None  # the voice does not depend on it


def display_offsets(original):
    """Maps a position in the Simplified text that is spoken back to a position in the text on the page."""
    if not converter():
        return lambda pos: pos  # simplified(): one character for one character
    convert = converter().convert
    positions = [0] + [len(convert(original[:i])) for i in range(1, len(original) + 1)]
    return lambda pos: min(range(len(positions)), key=lambda i: abs(positions[i] - pos))


def simplified(original, simple):
    if converter():
        return converter().convert(original)
    return simple if isinstance(simple, str) and len(simple) == len(original) else original


VERSION = "3.49.4"  # filled in for the phone by build.py
LOADING = threading.Lock()


def edge():
    """edge_tts. From voice-parts.zip its certificates would go through a temporary file, which was missing on a phone
    ("[Errno 2] No such file or directory"): they are handed over directly instead, checked just the same."""
    with LOADING:
        if "edge_tts" not in sys.modules and os.path.isfile(PARTS):
            import certifi
            real, where = ssl.create_default_context, certifi.where
            certifi.where = lambda: "certifi"
            # aiohttp makes a context of its own while it loads, from the system's certificates: from these too.
            ssl.create_default_context = lambda *a, **k: real(cadata=certifi.contents())
            ssl.SSLContext.set_default_verify_paths = lambda self: None  # for aiohttp's context for unchecked connections, never used here
            try:
                import edge_tts
            finally:
                ssl.create_default_context, certifi.where = real, where
                del ssl.SSLContext.set_default_verify_paths  # the built-in one again
        import edge_tts
        return edge_tts


async def synthesize(text, voice, rate, words):
    edge_tts = edge()
    options = {"boundary": "WordBoundary"} if words else {}
    audio, boundaries = bytearray(), []
    async for chunk in edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", **options).stream():
        if chunk["type"] == "audio":
            audio.extend(chunk["data"])
        elif words and chunk["type"] == "WordBoundary":
            start = chunk["offset"] / 10_000_000
            boundaries.append({"text": chunk["text"], "start": round(start, 4), "end": round(start + chunk["duration"] / 10_000_000, 4)})
    if not audio:
        raise RuntimeError("No audio returned")
    return bytes(audio), boundaries


def error(status, message):
    return status, json.dumps({"error": message}).encode(), "application/json"


def speak(raw, aligned):
    """Answers one request: (status, body, content type). aligned adds the time of every word."""
    if not available():
        return error(503, "Edge TTS is not installed: pip install edge-tts")
    try:
        data = json.loads(raw)
        original = str(data.get("text", ""))[:MAX_TEXT]
        voice, rate = data.get("voice", "zh-CN-YunxiNeural"), int(data.get("rate", 0))
    except (ValueError, TypeError, AttributeError):
        return error(400, "Invalid request")
    if not original.strip() or voice not in VOICES or not -50 <= rate <= 100:
        return error(400, "Invalid request")
    try:
        text = simplified(original, data.get("simple"))
        audio, boundaries = asyncio.run(synthesize(text, voice, rate, aligned))
        if not aligned:
            return 200, audio, "audio/mpeg"
        to_original, cursor = display_offsets(original), 0
        for b in boundaries:
            start = text.find(b["text"], cursor)
            if start < 0:
                continue
            cursor = start + len(b["text"])
            b["displayStart"], b["displayEnd"] = to_original(start), to_original(cursor)
        return 200, json.dumps({"audio": base64.b64encode(audio).decode("ascii"), "mime": "audio/mpeg", "boundaries": boundaries,
                                "duration": max((b["end"] for b in boundaries), default=0)}).encode(), "application/json"
    except Exception as e:  # noqa: BLE001
        why = str(e) or type(e).__name__
        if "name resolution" in why or "No address associated" in why or "Cannot connect" in why or "unreachable" in why:
            why = "no connection to Microsoft's voice service: " + why
        elif not isinstance(e, RuntimeError):  # the places it came from, last one first: nobody can look into a phone
            why += " | " + " < ".join(f"{os.path.basename(f.filename)}:{f.lineno}" for f in reversed(traceback.extract_tb(e.__traceback__)[-4:]))
        return error(502, why)


def check():
    """One line for the window of the phone's start script."""
    status, body, _ = speak(json.dumps({"text": "你好"}), False)
    return f"VOICE {VERSION}: OK" if status == 200 else f"VOICE {VERSION}: NOT WORKING - " + json.loads(body)["error"][:300]
