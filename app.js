(() => {
  const $ = id => document.getElementById(id);
  const note = (text, bad) => { $("note").textContent = text; $("note").className = "note" + (bad ? " err" : ""); };
  const here = new URL("./", location.href);
  const lastRead = id => { try { return localStorage.getItem("cnr-last-" + id) || ""; } catch { return ""; } };

  // The same novel saved from several websites is one card. Titles are compared without spaces, punctuation or
  // the traditional/simplified difference (a small table of the characters novel titles use most).
  const TRAD = "門見說風雲頭經閣靈氣鐘聲問傳書當對從來這個們時學國會後發過開關無為樣動長點問間難電車東馬鳥魚龍鳳廣歲兒體與業萬點師機械戰鬥帝務義亂擁屬藥獸寶劍號區產藝師陸陰陽陣隊隨險雜離雙鄉頂順須飛養驗骨髮鬧鳳麼點龜愛爺紅級綠網線練組細終結絕統給維綜縱總繼續幾劉張陳楊趙馬歷厲壓幣應歡歸漢決淵滅湯滿濟灣無煉熱爐獨獵環現瑪電畫當睜礎禪離稱種穩窮築簡羅義習聖聽職腦臺興舊薦藍藥處號蟲蟲衛術補製複見規視覺觀計認讓記訓許設證評詞話該誰調談諸謀謝識變負財貴買賣資賊贈趕跡踐軍輕輩轉辦農達遠連進運選遺還邊鄧鎮鐵鑒長門閃閉閒闖陸隱雞難雲電霧韓頁頓預領頭頻題顏願類顯風飄餘館馬駕驚魔魚鮮鳴麗黃點齊齒龍敵奪蠱贏夢創憶殺隻嗎擊遲寫讀團園圖塵遊極樂橫歐殘毀氫湧溝滾燈燒牠狀猶獄獲療盜盡監碼礙禮穩竊範節籠紀紫絲織羅習聯肅腳膽臨艦茲莊華萬葉蓋藏虛補襲親觸試詭語誅請諜護豐貓貝賜贖輪轟適邁鄰釋鋒錄鍊鎖鑰門闊陣陰隻雖霸靜韻響頻顆飯馭驅髒魯鯨鹽麥黨齡";
  const SIMP = "门见说风云头经阁灵气钟声问传书当对从来这个们时学国会后发过开关无为样动长点问间难电车东马鸟鱼龙凤广岁儿体与业万点师机械战斗帝务义乱拥属药兽宝剑号区产艺师陆阴阳阵队随险杂离双乡顶顺须飞养验骨发闹凤么点龟爱爷红级绿网线练组细终结绝统给维综纵总继续几刘张陈杨赵马历厉压币应欢归汉决渊灭汤满济湾无炼热炉独猎环现玛电画当睁础禅离称种稳穷筑简罗义习圣听职脑台兴旧荐蓝药处号虫虫卫术补制复见规视觉观计认让记训许设证评词话该谁调谈诸谋谢识变负财贵买卖资贼赠赶迹践军轻辈转办农达远连进运选遗还边邓镇铁鉴长门闪闭闲闯陆隐鸡难云电雾韩页顿预领头频题颜愿类显风飘余馆马驾惊魔鱼鲜鸣丽黄点齐齿龙敌夺蛊赢梦创忆杀只吗击迟写读团园图尘游极乐横欧残毁氢涌沟滚灯烧它状犹狱获疗盗尽监码碍礼稳窃范节笼纪紫丝织罗习联肃脚胆临舰兹庄华万叶盖藏虚补袭亲触试诡语诛请谍护丰猫贝赐赎轮轰适迈邻释锋录炼锁钥门阔阵阴只虽霸静韵响频颗饭驭驱脏鲁鲸盐麦党龄";
  const FOLD = new Map(); for (let i = 0; i < TRAD.length && i < SIMP.length; i++) if (!FOLD.has(TRAD[i])) FOLD.set(TRAD[i], SIMP[i]);
  const nameKey = t => [...String(t || "").normalize("NFKC").toLowerCase().replace(/[\s\p{P}\p{S}]+/gu, "")].map(c => FOLD.get(c) || c).join("");
  const chapterNo = n => n >= 100 ? Math.floor(n / 100) : n;
  // The chapter number written in a title (第12章), and whether a title is a later page of a split chapter ("(2/2)").
  const titleNo = t => { const m = String(t || "").match(/第\s*(\d+)\s*[章节節回]/); return m ? Number(m[1]) : null; };
  const laterPage = t => { const m = String(t || "").match(/[（(]\s*(\d{1,2})\s*[/／]\s*\d{1,2}\s*[)）]\s*$/); return !!m && +m[1] > 1; };
  // 1, 2, 3, 5 -> "1–3, 5"
  function ranges(numbers) {
    const sorted = [...new Set(numbers)].sort((a, b) => a - b), out = [];
    for (let i = 0; i < sorted.length;) { let j = i; while (j + 1 < sorted.length && sorted[j + 1] === sorted[j] + 1) j++; out.push(j > i ? `${sorted[i]}\u2013${sorted[j]}` : String(sorted[i])); i = j + 1; }
    return out.join(", ");
  }
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

  // The books grouped by novel, newest first.
  function groupBooks(books) {
    const groups = new Map();
    for (const book of [...books].sort((a, b) => (b.saved || 0) - (a.saved || 0))) { const key = nameKey(book.title) || book.id; if (!groups.has(key)) groups.set(key, []); groups.get(key).push(book); }
    return [...groups.values()];
  }
  window.CNRShelf = { chapterNo, ranges, group: groupBooks };

  async function render() {
    const books = (await CNRDB.books()).sort((a, b) => (b.saved || 0) - (a.saved || 0));
    const groups = new Map();
    for (const book of books) { const key = nameKey(book.title) || book.id; if (!groups.has(key)) groups.set(key, []); groups.get(key).push(book); }
    const list = $("books");
    list.textContent = "";
    for (const sources of groups.values()) {
      const lead = sources.find(b => b.cover) || sources[0];
      const item = document.createElement("li");
      item.className = "book";
      const cover = document.createElement("div");
      cover.className = "cover";
      if (lead.cover) cover.style.backgroundImage = `url("b/${encodeURIComponent(lead.id)}/cover")`; else cover.textContent = [...sources[0].title][0] || "書";
      const body = document.createElement("div");
      body.className = "grp";
      const h = document.createElement("h2"); h.textContent = sources[0].title;
      // A chapter is known by the number in its title (第12章), so the same chapter saved from two websites counts once and a
      // book saved before chapters were numbered ×100 still counts right; the stored number is the fallback. Later pages of a
      // split chapter ("(2/2)") are not chapters of their own.
      const all = sources.flatMap(b => b.list.filter(([, t]) => !laterPage(t)).map(([n, t]) => { const k = titleNo(t); return k ? "t" + k : "n" + chapterNo(n); }));
      const meta = document.createElement("small");
      meta.textContent = `${plural(new Set(all).size, "chapter")} saved${sources.length > 1 ? " from " + plural(sources.length, "website") : ""}`;
      body.append(h, meta);
      for (const book of sources) {
        const folder = "b/" + encodeURIComponent(book.id) + "/";
        const src = document.createElement("div");
        src.className = "src";
        const words = document.createElement("div");
        words.className = "words";
        const where = document.createElement("strong"); where.textContent = book.host || "This device";
        const what = document.createElement("small");
        what.textContent = `${plural(book.list.length, "chapter")} \u00b7 ${ranges(book.list.map(([n, t]) => titleNo(t) ?? chapterNo(n))) || "none"}`;
        words.append(where, what);
        const last = lastRead(book.id), first = book.list[0]?.[0];
        const go = document.createElement("a");
        go.className = "btn primary";
        const resume = last && new URL(last, location.href).href.startsWith(new URL(folder, here).href);
        go.href = resume ? last : (first != null ? `${folder}${first}.html` : "");
        go.textContent = resume ? "Continue" : "Start";
        const del = document.createElement("button"); del.type = "button"; del.textContent = "Remove";
        del.onclick = async () => { if (confirm(`Remove the chapters of \u201c${book.title}\u201d saved from ${book.host || "this device"}?`)) { await CNRDB.remove(book.id); await alsoGithub(book); render(); window.CNROverview?.refresh(); } };
        const row = document.createElement("div"); row.className = "row";
        row.append(go, del);
        src.append(words, row);
        body.append(src);
      }
      item.append(cover, body);
      list.append(item);
    }
    $("empty").hidden = books.length > 0;
    estimate();
  }

  // With sync on, the book's copy in the repository would otherwise come back on the next sync.
  async function alsoGithub(book) {
    if (!CNRSync.configured() || !confirm(`Also delete \u201c${book.title}\u201d from GitHub, so it does not come back on your other devices?`)) return;
    try { const n = await CNRSync.removeBook(book.id, text => note(text)); note(`Deleted ${n} ${n === 1 ? "file" : "files"} from GitHub.`); }
    catch (error) { note("GitHub: " + error.message, true); }
  }

  async function estimate() {
    try {
      const e = await navigator.storage.estimate();
      const mb = n => (n / 1048576 >= 10 ? Math.round(n / 1048576) : (n / 1048576).toFixed(1)) + " MB";
      $("space").textContent = `Using ${mb(e.usage)} of about ${mb(e.quota)} available to this app.`;
    } catch { $("space").textContent = ""; }
  }

  $("pick").onclick = () => $("files").click();
  $("files").onchange = async () => {
    let chapters = 0;
    const titles = new Set();
    for (const f of $("files").files) {
      try {
        const pack = JSON.parse(await f.text());
        const r = await CNRDB.add(pack);
        chapters += r.added; titles.add(pack.id);
      } catch (error) { note(`${f.name}: ${error.message === "Unexpected end of JSON input" || error.name === "SyntaxError" ? "not a book file" : error.message}`, true); }
    }
    $("files").value = "";
    if (titles.size) note(`Added ${titles.size} ${titles.size === 1 ? "book" : "books"} (${chapters} new chapters).`);
    await render();
  };

  // Books the userscript sent to the launcher's library folder are added here by themselves. Audio and narration
  // are added when a book is opened, because they need the reader.
  async function pullLibrary() {
    try {
      if ((await fetch("./", { cache: "no-store" })).headers.get("X-CNR-Launcher") !== "1") return;
      const files = await (await fetch("__library/list", { cache: "no-store", signal: AbortSignal.timeout(4000) })).json();
      let books = 0, chapters = 0, waiting = 0;
      for (const { name } of files) {
        if (!/\.cnrbook\.json$/i.test(name)) { waiting++; continue; }
        try {
          const r = await fetch("__library/file/" + encodeURIComponent(name), { cache: "no-store" });
          const result = await CNRDB.add(JSON.parse(await r.text()));
          books++; chapters += result.added;
          await fetch("__library/done?name=" + encodeURIComponent(name), { method: "POST", headers: { "X-CNR-Library": "1" } });
        } catch (error) { note(`${name}: ${error.message}`, true); }
      }
      if (books) { note(`Added ${books} ${books === 1 ? "book" : "books"} (${chapters} chapters) from the library folder.` + (waiting ? ` ${waiting} audio or narration ${waiting === 1 ? "file is" : "files are"} waiting; open a book to add ${waiting === 1 ? "it" : "them"}.` : "")); await render(); }
      else if (waiting) note(`${waiting} audio or narration ${waiting === 1 ? "file is" : "files are"} waiting in the library folder. Open a book to add ${waiting === 1 ? "it" : "them"}.`);
    } catch { /* no library folder reachable: the app was not opened with the launcher */ }
  }

  // ----- Sync across devices -----
  let syncing = false, syncedAt = 0;
  function syncView(state, text, detail = "") {
    const on = CNRSync.configured();
    $("syncDot").className = "dot " + (state || "");
    $("syncText").textContent = text;
    $("syncDetail").textContent = detail;
    $("syncDetail").className = state === "bad" ? "err" : "";
    $("syncForm").hidden = on;
    $("syncSave").hidden = on;
    $("syncNow").hidden = !on;
    $("syncOff").hidden = !on;
  }
  function syncIdle() {
    const c = CNRSync.config();
    if (!c) return syncView("", "Not set up", "Sync books and your reading place between your computer and phone through a private GitHub repository.");
    const last = CNRSync.last();
    syncView("ok", "Connected to " + c.repo, last ? "Last synced " + new Date(last.at).toLocaleString() + " · " + CNRSync.describe(last) : "Not synced yet.");
  }
  async function runSync(quiet) {
    if (syncing || !CNRSync.configured()) return;
    syncing = true; $("syncNow").disabled = $("syncSave").disabled = true;
    const c = CNRSync.config();
    try {
      syncView("", "Syncing with " + c.repo + "…");
      const summary = await CNRSync.sync(text => { $("syncDetail").textContent = text; });
      syncedAt = Date.now();
      await render();
      syncView("ok", "Synced with " + c.repo, CNRSync.describe(summary));
    } catch (error) {
      if (!quiet || !/Could not reach/.test(error.message)) syncView("bad", "Sync did not finish", error.message);
      else syncIdle();
    }
    syncing = false; $("syncNow").disabled = $("syncSave").disabled = false;
  }
  $("syncSave").onclick = () => {
    const repo = $("syncRepo").value.trim(), token = $("syncToken").value.trim();
    if (!/^[\w.-]+\/[\w.-]+$/.test(repo.replace(/^https?:\/\/github\.com\//, "").replace(/\/+$/, "").replace(/\.git$/, ""))) return syncView("bad", "Check the repository name", "Write it as your-name/repository-name.");
    if (!token) return syncView("bad", "Paste the access token", "It is the long code that starts with github_pat_ or ghp_.");
    CNRSync.save(repo, token); $("syncToken").value = ""; runSync();
  };
  $("syncNow").onclick = () => runSync();
  $("syncOff").onclick = () => { if (confirm("Disconnect this device from the GitHub library? Books stay on this device and in the repository.")) { CNRSync.clear(); syncIdle(); } };
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && Date.now() - syncedAt > 60000) runSync(true); });

  async function start() {
    if (location.protocol === "file:") {
      // Opened by double-clicking: saved chapters are made by a service worker, which browsers only run for a web address.
      $("state").textContent = "Start the app first";
      $("books").textContent = "";
      $("empty").hidden = true;
      note("This page was opened as a file, so it cannot show your books. Run start-linux-mac.sh (Linux or Mac) or start-windows.bat (Windows) from this folder. It opens http://localhost:8765/. See README.txt.", true);
      return;
    }
    if ("serviceWorker" in navigator) {
      try {
        await navigator.serviceWorker.register("sw.js");
        await navigator.serviceWorker.ready;
        $("state").textContent = "Ready \u2014 your saved books open with no connection.";
        // The script-conversion and pinyin helpers are kept the first time the shelf is opened with a connection, so they work offline.
        for (const u of ["https://cdn.jsdelivr.net/npm/opencc-js@1.0.5/dist/umd/full.js", "https://cdn.jsdelivr.net/npm/pinyin-pro@3.29.5/dist/index.js"]) fetch(u, { mode: "no-cors" }).catch(() => { });
      } catch { $("state").textContent = "Offline use is not available in this browser."; }
    } else $("state").textContent = "Offline use is not available in this browser.";
    try { if (navigator.storage?.persist && !(await navigator.storage.persisted())) $("keep").hidden = false; } catch { }
    $("keep").onclick = async () => { const ok = await navigator.storage.persist(); note(ok ? "Your browser will keep this app's books." : "Your browser did not agree. Installing the app to the home screen usually helps."); $("keep").hidden = ok; };
    try { await render(); } catch (error) { note("Storage is not available: " + error.message, true); }
    syncIdle();
    runSync(true);
    pullLibrary();
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") pullLibrary(); });
  }
  start();
})();
