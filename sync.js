// Keeps this app's library in step with a private GitHub repository, so a book saved on one device opens on another
// at the place you stopped. Books, reading position and (from the reader) narration travel; audio files do not. Files can be deleted from the repository too.
// Everything goes straight from this browser to GitHub with a token the person pastes in; nothing else is involved.
self.CNRSync = (() => {
  const KEY = "cnr-gsync", LAST = "cnr-gsync-last", PROGRESS = "cnr-gm:cnr-progress-v1";
  const read = key => { try { return JSON.parse(localStorage.getItem(key)); } catch { return null; } };
  const config = () => { const c = read(KEY); return c && c.repo && c.token ? { api: "https://api.github.com", branch: "", ...c } : null; };
  const enc = path => path.split("/").map(encodeURIComponent).join("/");
  // The app's own pages: the shelf is the folder itself, a reader page is two folders down (b/<id>/<n>.html).
  const root = () => new URL(/\/b\/[^/]+\/[^/]*$/.test(location.pathname) ? "../../" : "./", location.href);

  class GitHubError extends Error { constructor(status, text) { super(text); this.status = status; } }
  const explain = (status, message) =>
    status === 401 ? "GitHub did not accept the token. Make a new one and paste it again."
      : status === 403 ? "GitHub refused: the token needs Contents read and write access to this repository" + (message ? " (" + message + ")" : "") + "."
        : status === 404 ? "GitHub could not find that repository, or the token cannot see it. Check the name (owner/repository) and the token's access."
          : "GitHub said: " + (message || status);

  async function call(method, path, { body, accept, keepalive } = {}) {
    const c = config();
    if (!c) throw new Error("Sync is not set up");
    let r;
    try {
      r = await fetch(c.api + "/repos/" + c.repo + path, {
        method, keepalive, cache: "no-store",
        headers: { Authorization: "Bearer " + c.token, Accept: accept || "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", ...(body ? { "Content-Type": "application/json" } : {}) },
        body: body ? JSON.stringify(body) : undefined
      });
    } catch { throw new Error("Could not reach GitHub. Check the connection."); }
    if (!r.ok) { let m = ""; try { m = (await r.json()).message || ""; } catch { } throw Object.assign(new GitHubError(r.status, explain(r.status, m)), { raw: m }); }
    return r;
  }
  async function branch() {
    const c = config();
    if (c.branch) return c.branch;
    const b = (await (await call("GET", "")).json()).default_branch || "main";
    localStorage.setItem(KEY, JSON.stringify({ ...read(KEY), branch: b }));
    return b;
  }
  const b64 = bytes => new Promise((resolve, reject) => {
    const f = new FileReader();
    f.onload = () => resolve(String(f.result).split(",")[1] || "");
    f.onerror = () => reject(f.error);
    f.readAsDataURL(new Blob([bytes]));
  });

  // Every file in the repository: path -> { sha, size }.
  async function tree() {
    try {
      const j = await (await call("GET", `/git/trees/${encodeURIComponent(await branch())}?recursive=1`)).json();
      return new Map(j.tree.filter(t => t.type === "blob").map(t => [t.path, t]));
    } catch (error) { if (error.status === 409 || error.status === 404 && /empty/i.test(error.message)) return new Map(); throw error; }
  }
  async function getBytes(path) { return (await call("GET", `/contents/${enc(path)}?ref=${encodeURIComponent(await branch())}`, { accept: "application/vnd.github.raw+json" })).arrayBuffer(); }
  async function getText(path) { return new TextDecoder().decode(await getBytes(path)); }
  // A small JSON file with the sha needed to replace it; null when it is not there yet.
  async function getJson(path) {
    try {
      const j = await (await call("GET", `/contents/${enc(path)}?ref=${encodeURIComponent(await branch())}`)).json();
      const bin = atob(String(j.content || "").replace(/\s/g, "")), bytes = Uint8Array.from(bin, ch => ch.charCodeAt(0));
      return { sha: j.sha, data: JSON.parse(new TextDecoder().decode(bytes)) };
    } catch (error) { if (error.status === 404 || error.status === 409) return null; throw error; }
  }
  async function put(path, data, sha, message, keepalive) {
    const bytes = typeof data === "string" ? new TextEncoder().encode(data) : data;
    const body = { message: message || "Update " + path, content: await b64(bytes), ...(sha ? { sha } : {}) };
    let r;
    try { r = await call("PUT", `/contents/${enc(path)}`, { keepalive, body: { ...body, branch: await branch() } }); }
    catch (error) {
      // A repository with nothing in it yet has no branch to name: leaving the branch out makes GitHub start it.
      if (error.status !== 404 || sha) throw error;
      r = await call("PUT", `/contents/${enc(path)}`, { keepalive, body });
    }
    return (await r.json()).content.sha;
  }
  // Replace a small JSON file by merging into what is there; one retry if another device wrote in between.
  async function mergeJson(path, fallback, merge, message, keepalive) {
    for (let attempt = 0; attempt < 2; attempt++) {
      const have = await getJson(path), data = have?.data || fallback();
      if (!merge(data)) return false;
      try { await put(path, JSON.stringify(data), have?.sha, message, keepalive); return true; }
      catch (error) { if (attempt || ![409, 422].includes(error.status)) throw error; }
    }
  }

  // ----- Books -----
  async function buildPack(id) {
    const book = await CNRDB.book(id);
    const chapters = [];
    for (const [n] of book.list) { const c = await CNRDB.chapter(id, n); if (c) chapters.push({ n, title: c.title, paragraphs: c.paragraphs }); }
    return { format: "cnr-book", v: 1, id, title: book.title, host: book.host, source: book.source, saved: book.saved, cover: (await CNRDB.cover(id))?.data || "", chapters };
  }
  async function books(report) {
    const out = { pulled: [], pushed: [] };
    const local = new Map((await CNRDB.books()).map(b => [b.id, b]));
    const files = await tree(), manifest = await getJson("manifest.json");
    const remote = manifest?.data.books || {};
    const next = {};
    for (const [id, info] of Object.entries(remote)) {
      const mine = local.get(id);
      if (!mine || mine.list.length < info.chapters) {
        report(`Downloading ${info.title}…`);
        await CNRDB.add(JSON.parse(await getText(`books/${id}.json`)));
        out.pulled.push(info.title);
        local.set(id, await CNRDB.book(id));
      }
    }
    let changed = false;
    for (const [id, book] of local) {
      const info = remote[id];
      if (!info || book.list.length > info.chapters) {
        report(`Sending ${book.title} (${book.list.length} chapters)…`);
        const pack = await buildPack(id);
        await put(`books/${id}.json`, JSON.stringify(pack), files.get(`books/${id}.json`)?.sha, `Save ${book.title}`);
        out.pushed.push(book.title); changed = true;
      }
      next[id] = { title: book.title, chapters: book.list.length };
    }
    if (changed || !manifest) await mergeJson("manifest.json", () => ({ v: 1, books: {} }), d => { Object.assign(d.books, next); return true; }, "Update library");
    return out;
  }

  // ----- Reading position -----
  const readProgress = () => { try { return JSON.parse(JSON.parse(localStorage.getItem(PROGRESS)) || "{}"); } catch { return {}; } };
  const writeProgress = all => localStorage.setItem(PROGRESS, JSON.stringify(JSON.stringify(all)));
  const localKey = id => new URL("b/" + encodeURIComponent(id) + "/", root()).href;
  function localPositions() {
    const out = {};
    for (const [key, e] of Object.entries(readProgress())) {
      const m = key.match(/\/b\/([^/]+)\/$/), n = String(e?.url || "").match(/\/(\d+)\.html/);
      if (!m || !n || !e.time) continue;
      out[decodeURIComponent(m[1])] = { n: +n[1], line: e.line, quote: e.quote, percent: e.percent, title: e.title, time: e.time };
    }
    return out;
  }
  async function positions(keepalive = false) {
    const out = { pulled: [], pushed: 0 };
    const mine = localPositions(), known = new Map((await CNRDB.books()).map(b => [b.id, b]));
    const pull = {};
    await mergeJson("positions.json", () => ({ v: 1, positions: {} }), data => {
      let changed = false;
      out.pushed = 0;
      for (const id of Object.keys(pull)) delete pull[id];
      for (const [id, p] of Object.entries(mine)) if (!(data.positions[id]?.time >= p.time) && known.has(id)) { data.positions[id] = p; out.pushed++; changed = true; }
      for (const [id, p] of Object.entries(data.positions)) if (known.has(id) && p.time > (mine[id]?.time || 0)) pull[id] = p;
      return changed;
    }, "Update reading position", keepalive);
    const all = readProgress();
    for (const [id, p] of Object.entries(pull)) {
      const url = new URL(`b/${encodeURIComponent(id)}/${p.n}.html`, root()).href, old = all[localKey(id)] || {};
      all[localKey(id)] = { ...old, url, line: p.line, quote: p.quote, percent: p.percent, title: p.title, name: known.get(id).title, time: p.time, visited: [...new Set([...(old.visited || []), url])] };
      try { localStorage.setItem("cnr-last-" + id, new URL(url).pathname); } catch { }
      out.pulled.push(known.get(id).title);
    }
    if (out.pulled.length) writeProgress(all);
    return out;
  }

  // ----- Deleting from the repository -----
  async function removeFile(path, sha, message) {
    await call("DELETE", `/contents/${enc(path)}`, { body: { message: message || "Delete " + path, sha, branch: await branch() } });
  }
  // Takes a book out of the list the devices share, so another device does not bring it back.
  async function forget(id) {
    await mergeJson("manifest.json", () => ({ v: 1, books: {} }), d => { if (!d.books?.[id]) return false; delete d.books[id]; return true; }, "Update library");
    await mergeJson("positions.json", () => ({ v: 1, positions: {} }), d => { if (!d.positions?.[id]) return false; delete d.positions[id]; return true; }, "Update reading position");
  }
  // Deletes files one after another (GitHub refuses parallel commits to one branch). Returns how many went.
  async function removeAll(paths, report = () => { }) {
    const files = await tree();
    let done = 0;
    for (const path of paths) {
      const f = files.get(path);
      if (!f) continue;
      report(`Deleting ${path} (${done + 1} of ${paths.length})…`);
      await removeFile(path, f.sha);
      done++;
    }
    return done;
  }
  // A book's file, all its narration, and its place in the shared lists.
  async function removeBook(id, report = () => { }) {
    const files = await tree();
    const paths = [...files.keys()].filter(p => p === `books/${id}.json` || p.startsWith(`narration/${id}/`));
    const n = await removeAll(paths, report);
    await forget(id);
    return n;
  }

  async function sync(report = () => { }) {
    if (!config()) throw new Error("Sync is not set up");
    report("Connecting to GitHub…");
    const b = await books(report);
    report("Syncing your place…");
    const p = await positions();
    const summary = { at: Date.now(), booksPulled: b.pulled, booksPushed: b.pushed, placePulled: p.pulled, placePushed: p.pushed };
    localStorage.setItem(LAST, JSON.stringify(summary));
    return summary;
  }
  function describe(s) {
    const bits = [];
    if (s.booksPulled?.length) bits.push(`${s.booksPulled.length} ${s.booksPulled.length === 1 ? "book" : "books"} downloaded`);
    if (s.booksPushed?.length) bits.push(`${s.booksPushed.length} ${s.booksPushed.length === 1 ? "book" : "books"} sent`);
    if (s.placePulled?.length) bits.push(`place updated for ${s.placePulled.join(", ")}`);
    if (s.placePushed) bits.push("your place sent");
    return bits.length ? bits.join(" · ") : "Everything was already up to date";
  }

  return {
    config, configured: () => !!config(), last: () => read(LAST), describe, root,
    save(repo, token, extra = {}) { localStorage.setItem(KEY, JSON.stringify({ repo: String(repo).trim().replace(/^https?:\/\/github\.com\//, "").replace(/\.git$|\/+$/g, ""), token: String(token).trim(), ...extra })); },
    clear() { localStorage.removeItem(KEY); localStorage.removeItem(LAST); },
    sync, positions, tree, getBytes, getJson, put, removeAll, removeBook, forget,
    // Used by the reader on a page's way out: sends your place without waiting.
    quickPosition() { if (config()) positions(true).catch(() => { }); }
  };
})();
