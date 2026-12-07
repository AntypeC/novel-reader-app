// A small stand-in for the parts of Tampermonkey the reader uses, so the same reader runs on the app's pages.
// Saved values live in this app's own browser storage; requests go out with fetch (only reading offline matters here).
(() => {
  const PREFIX = "cnr-gm:";
  const listeners = [];
  const read = k => { try { const v = localStorage.getItem(PREFIX + k); return v === null ? undefined : JSON.parse(v); } catch { return undefined; } };
  window.GM_info = { script: { name: "Chinese Novel Reader (app)", version: "app", uuid: "app" } };
  window.GM_getValue = (k, d) => { const v = read(k); return v === undefined ? d : v; };
  window.GM_setValue = (k, v) => {
    const old = read(k);
    try { localStorage.setItem(PREFIX + k, JSON.stringify(v)); } catch { /* storage full */ }
    for (const [name, f] of listeners) if (name === k) { try { f(k, old, v, false); } catch { } }
  };
  window.GM_deleteValue = k => { try { localStorage.removeItem(PREFIX + k); } catch { } };
  window.GM_listValues = () => Object.keys(localStorage).filter(k => k.startsWith(PREFIX)).map(k => k.slice(PREFIX.length));
  window.GM_addValueChangeListener = (name, f) => { listeners.push([name, f]); };
  window.addEventListener("storage", e => {
    if (!e.key?.startsWith(PREFIX)) return;
    const name = e.key.slice(PREFIX.length);
    for (const [n, f] of listeners) if (n === name) { try { f(name, e.oldValue && JSON.parse(e.oldValue), e.newValue && JSON.parse(e.newValue), true); } catch { } }
  });
  window.GM_xmlhttpRequest = o => {
    const control = new AbortController();
    const timer = o.timeout ? setTimeout(() => { control.abort(); o.ontimeout?.({}); }, o.timeout) : 0;
    fetch(o.url, { method: o.method || "GET", headers: o.headers, body: o.data, signal: control.signal }).then(async r => {
      clearTimeout(timer);
      const headers = [...r.headers].map(([k, v]) => k + ": " + v).join("\r\n");
      const kind = o.responseType;
      const response = kind === "blob" ? await r.blob() : kind === "arraybuffer" ? await r.arrayBuffer() : undefined;
      o.onload?.({ status: r.status, statusText: r.statusText, responseHeaders: headers, response, responseText: kind === "blob" || kind === "arraybuffer" ? "" : await r.text(), finalUrl: r.url });
    }).catch(error => { clearTimeout(timer); if (error.name === "AbortError") o.onabort?.({}); else o.onerror?.({ error: String(error) }); });
    return { abort: () => control.abort() };
  };
  window.unsafeWindow = window;
  window.__cnrStandalone = true;
})();
