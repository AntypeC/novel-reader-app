// The overview: what is stored on this device (text, narration, audio) for every novel without opening any of them,
// and what is in the GitHub repository, with the means to delete it from there.
(() => {
  const $ = id => document.getElementById(id);
  const mb = n => n >= 1073741824 ? (n / 1073741824).toFixed(1) + " GB" : n / 1048576 >= 10 ? Math.round(n / 1048576) + " MB" : n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

  // ----- Tabs -----
  const panes = ["books", "overview", "sync"];
  function show(name, remember = true) {
    for (const p of panes) { $("pane-" + p).hidden = p !== name; $("tab-" + p).setAttribute("aria-selected", String(p === name)); }
    if (remember) try { localStorage.setItem("cnr-shelf-tab", name); } catch { }
    if (name === "overview") overview();
    if (name === "sync") remoteIdle();
  }
  for (const p of panes) $("tab-" + p).onclick = () => show(p);

  // ----- What narration and audio hold (read straight from the reader's own databases) -----
  async function exists(name) { try { return !indexedDB.databases || (await indexedDB.databases()).some(d => d.name === name); } catch { return false; } }
  async function rows(dbName, store) {
    if (!(await exists(dbName))) return [];
    return new Promise(resolve => {
      const r = indexedDB.open(dbName);
      r.onerror = () => resolve([]);
      r.onsuccess = () => {
        const db = r.result;
        if (!db.objectStoreNames.contains(store)) { db.close(); return resolve([]); }
        const q = db.transaction(store).objectStore(store).getAll();
        q.onsuccess = () => { db.close(); resolve(q.result || []); };
        q.onerror = () => { db.close(); resolve([]); };
      };
    });
  }

  const LANES = [["text", "Text", "#d9a441"], ["voice", "Voice", "var(--accent)"]];
  // A strip of up to 60 cells over chapters 1..max; a cell is filled by how many of its chapters are saved.
  function strip(have, max, color) {
    const wrap = el("div", "strip"), cells = Math.min(60, Math.max(1, max));
    for (let i = 0; i < cells; i++) {
      const a = Math.floor(i * max / cells) + 1, b = Math.floor((i + 1) * max / cells);
      let n = 0; for (let c = a; c <= b; c++) if (have.has(c)) n++;
      const f = b >= a ? n / (b - a + 1) : 0, cell = el("i");
      if (f > 0) cell.style.background = f >= 1 ? color : `linear-gradient(to right, ${color} ${Math.round(f * 100)}%, var(--empty) ${Math.round(f * 100)}%)`;
      wrap.append(cell);
    }
    return wrap;
  }

  let token = 0;
  async function overview() {
    const mine = ++token, box = $("overview");
    box.textContent = "Counting…";
    const shelf = window.CNRShelf;
    const [books, text, meta, parts, est] = await Promise.all([CNRDB.books(), CNRDB.textSizes().catch(() => ({})), rows("cnr-narration-v1", "meta"), rows("cnr-offline-v1", "parts"), navigator.storage?.estimate?.().catch(() => null)]);
    if (mine !== token) return;
    const voiceBy = new Map(), audioBy = new Map();
    for (const m of meta) { const v = voiceBy.get(m.book) || { bytes: 0, chapters: new Set() }; v.bytes += m.bytes || 0; v.chapters.add(shelf.chapterNo(Number(m.chapter))); voiceBy.set(m.book, v); }
    for (const p of parts) if (p.state === "done" && p.novel) { const a = audioBy.get(p.novel) || { bytes: 0, count: 0 }; a.bytes += p.size || 0; a.count++; audioBy.set(p.novel, a); }
    const total = { text: 0, voice: 0, audio: 0 };
    for (const v of Object.values(text)) total.text += v;
    for (const v of voiceBy.values()) total.voice += v.bytes;
    for (const v of audioBy.values()) total.audio += v.bytes;
    // clips of narration not tied to a book listed above still take space
    box.textContent = "";

    const store = el("section", "card");
    store.append(el("h3", null, "Storage on this device"));
    const used = total.text + total.voice + total.audio;
    store.append(el("p", "sub", used ? `${mb(used)} saved` + (est?.quota ? ` of about ${mb(est.quota)} this app may use` : "") + (est?.usage ? ` · the browser counts ${mb(est.usage)} in all` : "") : "Nothing saved yet"));
    if (used) {
      const meter = el("div", "meter"), legend = el("div", "legend");
      for (const [k, name, color] of [["text", "Text", "#d9a441"], ["voice", "Voice", "var(--accent)"], ["audio", "Audio", "#3fbf73"]]) {
        if (!total[k]) continue;
        const seg = el("i"); seg.style.flex = String(total[k]); seg.style.background = color; meter.append(seg);
        const key = el("span", null, `${name} ${mb(total[k])}`); key.style.setProperty("--k", color); legend.append(key);
      }
      store.append(meter, legend);
    }
    box.append(store);

    const groups = shelf.group(books);
    for (const sources of groups) {
      const max = Math.max(1, ...sources.flatMap(b => b.list.map(([n]) => shelf.chapterNo(n))));
      const have = { text: new Set(), voice: new Set() };
      let bytes = { text: 0, voice: 0, audio: 0 }, parts = 0;
      for (const b of sources) {
        for (const [n] of b.list) have.text.add(shelf.chapterNo(n));
        bytes.text += text[b.id] || 0;
        const v = voiceBy.get(b.id); if (v) { v.chapters.forEach(c => have.voice.add(c)); bytes.voice += v.bytes; }
        const a = audioBy.get(b.id); if (a) { bytes.audio += a.bytes; parts += a.count; }
      }
      const card = el("section", "card");
      card.append(el("h3", null, sources[0].title));
      card.append(el("p", "sub", `${plural(have.text.size, "chapter")} · ` + shelf.ranges([...have.text])));
      for (const [lane, name, color] of LANES) {
        const row = el("div", "lane"), label = el("span", "lname", name);
        label.style.color = color;
        const size = el("small", null, have[lane].size ? `${plural(have[lane].size, "chapter")} · ${mb(bytes[lane])}` : "none");
        row.append(label, strip(have[lane], max, color), size);
        card.append(row);
      }
      const row = el("div", "lane"), label = el("span", "lname", "Audio");
      label.style.color = "#3fbf73";
      row.append(label, el("span", "audio", parts ? `${plural(parts, "Bilibili part")} · ${mb(bytes.audio)}` : "none"));
      card.append(row);
      if (sources.length > 1) card.append(el("p", "hint", "Saved from " + sources.map(b => b.host || "this device").join(", ")));
      box.append(card);
    }
    if (!groups.length) box.append(el("p", "hint", "No books saved yet."));
  }

  // ----- GitHub: what is stored there, and deleting it -----
  const remote = $("remote");
  function remoteIdle() {
    remote.textContent = "";
    if (!CNRSync.configured()) { remote.append(el("p", "hint", "Connect a repository above to see what is stored there.")); return; }
    const b = el("button", "primary", "Check what is on GitHub"); b.type = "button"; b.onclick = remoteLoad;
    remote.append(b);
  }
  async function remoteLoad() {
    remote.textContent = "Reading the repository…";
    try {
      const [files, manifest] = await Promise.all([CNRSync.tree(), CNRSync.getJson("manifest.json")]);
      const names = manifest?.data?.books || {}, local = new Map((await CNRDB.books()).map(x => [x.id, x]));
      const items = new Map(); // id -> { book, narration: Map(voice -> {n, bytes}), paths }
      const other = [];
      let kinds = { books: 0, narration: 0, other: 0 };
      for (const [path, f] of files) {
        const size = f.size || 0;
        let m;
        if ((m = path.match(/^books\/([^/]+)\.json$/))) { const it = items.get(m[1]) || { narration: new Map(), paths: [] }; it.book = size; it.paths.push(path); items.set(m[1], it); kinds.books += size; }
        else if ((m = path.match(/^narration\/([^/]+)\/([^/]+)\/[^/]+\.bin$/))) { const it = items.get(m[1]) || { narration: new Map(), paths: [] }; const v = it.narration.get(m[2]) || { n: 0, bytes: 0, paths: [] }; v.n++; v.bytes += size; v.paths.push(path); it.narration.set(m[2], v); it.paths.push(path); items.set(m[1], it); kinds.narration += size; }
        else { other.push([path, size]); kinds.other += size; }
      }
      remote.textContent = "";
      const total = kinds.books + kinds.narration + kinds.other;
      const head = el("div", "card");
      head.append(el("h3", null, "In the repository"));
      head.append(el("p", "sub", total ? `${mb(total)} in ${plural(files.size, "file")}. GitHub suggests keeping a repository under about 1 GB.` : "The repository is empty."));
      if (total) {
        const meter = el("div", "meter"), legend = el("div", "legend");
        for (const [k, name, color] of [["books", "Books", "#d9a441"], ["narration", "Narration", "var(--accent)"], ["other", "Sync files", "var(--line)"]]) {
          if (!kinds[k]) continue;
          const seg = el("i"); seg.style.flex = String(kinds[k]); seg.style.background = color; meter.append(seg);
          const key = el("span", null, `${name} ${mb(kinds[k])}`); key.style.setProperty("--k", color); legend.append(key);
        }
        head.append(meter, legend);
      }
      remote.append(head);
      const report = text => { status.textContent = text; };
      const status = el("p", "note", "");
      for (const [id, it] of [...items].sort((a, b) => (names[a[0]]?.title || a[0]).localeCompare(names[b[0]]?.title || b[0]))) {
        const title = names[id]?.title || local.get(id)?.title || id;
        const card = el("section", "card");
        card.append(el("h3", null, title));
        const lines = [];
        if (it.book != null) lines.push(`Book text ${mb(it.book)}` + (names[id]?.chapters ? ` · ${plural(names[id].chapters, "chapter")}` : ""));
        for (const [voice, v] of it.narration) lines.push(`Narration (${voice}) ${plural(v.n, "chapter")} · ${mb(v.bytes)}`);
        for (const l of lines) card.append(el("p", "sub", l));
        if (local.has(id)) card.append(el("p", "hint", "This device still has the book, so the next sync would upload it again. Use Remove on the shelf to delete it everywhere."));
        const row = el("div", "row");
        const del = el("button", null, "Delete from GitHub"); del.type = "button";
        del.onclick = async () => {
          if (!confirm(`Delete “${title}” from GitHub (${plural(it.paths.length, "file")})? This device keeps its own copy.`)) return;
          del.disabled = true;
          try { const n = await CNRSync.removeBook(id, report); note(`Deleted ${plural(n, "file")} of “${title}” from GitHub.`); await remoteLoad(); }
          catch (error) { report(error.message); del.disabled = false; }
        };
        row.append(del);
        for (const [voice, v] of it.narration) {
          const one = el("button", null, `Delete ${voice} narration`); one.type = "button";
          one.onclick = async () => {
            if (!confirm(`Delete the ${voice} narration of “${title}” (${plural(v.n, "chapter")}) from GitHub?`)) return;
            one.disabled = true;
            try { const n = await CNRSync.removeAll(v.paths, report); note(`Deleted ${plural(n, "file")}.`); await remoteLoad(); } catch (error) { report(error.message); one.disabled = false; }
          };
          row.append(one);
        }
        card.append(row);
        remote.append(card);
      }
      if (other.length) { const c = el("section", "card"); c.append(el("h3", null, "Sync files")); for (const [path, size] of other) c.append(el("p", "sub", `${path} · ${mb(size)}`)); c.append(el("p", "hint", "These keep your devices in step. Leave them.")); remote.append(c); }
      remote.append(status);
      remote.append(el("p", "hint", "Deleted files stay in the repository's history on GitHub, so its total size on GitHub does not shrink."));
    } catch (error) { remote.textContent = ""; remote.append(el("p", "err", error.message)); const b = el("button", null, "Try again"); b.type = "button"; b.onclick = remoteLoad; remote.append(b); }
  }
  const note = text => { $("note").textContent = text; $("note").className = "note"; };

  window.CNROverview = { show, refresh: () => { if (!$("pane-overview").hidden) overview(); } };
  let first = "books"; try { first = localStorage.getItem("cnr-shelf-tab") || "books"; } catch { }
  show(panes.includes(first) ? first : "books", false);
})();
