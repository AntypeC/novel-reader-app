"""What the launcher is working on, in plain words: for its own window and for the reader's Activity panel (GET /__library/now).

now() says what a job is doing, end() how it went. Each change is one line in the window. Nothing is kept on disk.
"""
import threading, time

KINDS = {
    "pictures": "AI background",
    "passage": "Picture of a passage",
    "match": "Match by meaning",
    "transcribe": "Write subtitles for a video",
    "ocr": "Read the text in the comic's pictures",
    "audio": "Download a video's audio",
}
STEPS = {
    "queued": "waiting for its turn",
    "waiting": "waiting for the graphics card",
    "novel": "getting to know the novel",
    "reading": "reading the chapter, part {done} of {total}",
    "choosing": "choosing what to show, scene {done} of {total}",
    "drawing": "drawing scene {done} of {total}",
    "checking": "checking the picture of scene {done} of {total}",
    "one": "making the picture",
    "words": "comparing what is said",
    "looking": "looking at scene {done} of {total}",
    "pages": "reading the pages",
    "audio": "getting the audio",
    "loading": "loading the speech model",
    "listening": "writing down what is said",
}
WHY = {"notchinese": "the speech is not Chinese", "noengine": "no program to read pictures is installed", "noytdlp": "yt-dlp is not installed"}
COUNTED = ("reading", "choosing", "drawing", "checking", "looking")   # a new number is a new line; percentages and pages are not
KEEP = 60
lock = threading.Lock()
rows, past = {}, []
number = 0


def say(kind, about, text):
    print("%s  %s%s: %s" % (time.strftime("%H:%M:%S"), KINDS[kind], " · " + about if about else "", text), flush=True)


def now(key, kind, step, about="", done=0, total=0):
    """The job `key` is at this step. about: the chapter or video."""
    with lock:
        old = rows.get(key)
        rows[key] = {"id": key, "kind": kind, "step": step, "about": about, "done": done, "total": total,
                     "since": old["since"] if old else int(time.time() * 1000)}
        new = not old or (old["step"], old["about"]) != (step, about) or (step in COUNTED and old["done"] != done)
    if new:
        say(kind, about, STEPS[step].format(done=done, total=total))


def end(key, result="done", detail=""):
    """The job is over: done, stopped or error. Nothing happens when it was not running."""
    global number
    detail = WHY.get(str(detail), str(detail))
    with lock:
        row = rows.pop(key, None)
        if not row:
            return
        number += 1
        past.append({"n": number, "t": int(time.time() * 1000), "kind": row["kind"], "about": row["about"], "result": result, "detail": detail[:300], "since": row["since"]})
        del past[:-KEEP]
    seconds = round(time.time() - row["since"] / 1000)
    say(row["kind"], row["about"], {"done": "finished", "stopped": "stopped", "error": "could not be done"}[result] + (" (%s)" % detail if detail else "") + ", %d s" % seconds)


def state():
    with lock:
        return {"now": [dict(r) for r in rows.values()], "past": [dict(p) for p in past]}
