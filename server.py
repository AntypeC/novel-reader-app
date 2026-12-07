#!/usr/bin/env python3
"""Serves the reader app on this computer only, and lets the app reach your local Edge TTS server.

The app lives at http://localhost:8780/ . Its Narration downloads call /__tts/..., which this program passes on
to the TTS server on this computer (127.0.0.1:8765, the same one the userscript uses). Nothing else is forwarded,
and nothing outside this computer can connect.
"""
import http.server, json, os, re, socketserver, sys, urllib.error, urllib.parse, urllib.request

PORT = 8780
TTS = "http://127.0.0.1:8765"
ALLOWED_POST = {"/__tts/tts-aligned": "/tts-aligned", "/__tts/tts": "/tts"}
HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}

# The inbox: the userscript puts books, audio and narration in the "library" folder next to this file, and the app
# picks them up. Only these file kinds are accepted, and a sender must send the X-CNR-Library header, which a web
# page from another site cannot do without this server's permission (it never gives it).
LIBRARY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "library")
KINDS = (".cnrbook.json", ".cnrpanel.json", ".cnraudio", ".cnrnarr.json")
MAX_FILE = 600 * 1024 * 1024


def library_name(raw):
    name = os.path.basename(urllib.parse.unquote(raw or "")).strip()
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", name)[:150]
    return name if name and not name.startswith(".") and name.lower().endswith(KINDS) else None


class Handler(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if "/__tts/" not in self.path:  # the narration downloads would fill the window
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def end_headers(self):
        self.send_header("X-CNR-Launcher", "1")  # tells the app's pages that the library folder exists
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    # Only this app's own pages may use the bridge: a web page from elsewhere cannot spend your TTS server.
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

    def sender_ok(self):
        return self.headers.get("Host", "") in HOSTS and self.headers.get("X-CNR-Library") == "1"

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/__library/"):
            if not (self.trusted() or self.sender_ok()):
                return self.reply(403)
            if path == "/__library/ping":
                return self.reply(200, b'{"ok":true,"app":"novel-reader"}')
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
        if path == "/__tts/ping":
            if not self.trusted():
                return self.reply(403)
            try:
                urllib.request.urlopen(TTS + "/", timeout=1.5)
                return self.reply(200, b'{"up":true}')
            except urllib.error.HTTPError:
                return self.reply(200, b'{"up":true}')  # it answered, which is all we need to know
            except Exception:
                return self.reply(502, b'{"up":false}')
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
        target = ALLOWED_POST.get(self.path.split("?")[0])
        if not target or not self.trusted():
            return self.reply(404 if not target else 403)
        size = int(self.headers.get("Content-Length") or 0)
        if size > 200_000:
            return self.reply(413)
        body = self.rfile.read(size)
        request = urllib.request.Request(TTS + target, data=body, method="POST", headers={"Content-Type": "application/json"})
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


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    Server(("127.0.0.1", PORT), Handler).serve_forever()
