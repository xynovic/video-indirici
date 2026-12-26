// On every other site: an "İndir" button in the corner of the video under the mouse.
(() => {
  const host = location.hostname;
  const embedded = /^\/embed\//.test(location.pathname);
  if ((/^(www\.)?youtube\.com$/.test(host) && !embedded) || /^(x|twitter)\.com$/.test(host)) return; // content.js is there

  // How the link of one post looks on sites that show many videos on one page
  const POSTS = [
    [/(^|\.)instagram\.com$/, /^\/([\w.]+\/)?(p|reel|reels|tv)\/[\w-]{5,}/],
    [/(^|\.)tiktok\.com$/, /^\/@[^/]+\/video\/\d+/],
    [/(^|\.)facebook\.com$/, /^\/(reel\/\d+|watch\/?\?(.*&)?v=\d+|[^/]+\/videos\/|share\/[vr]\/|video\.php\?|story\.php\?)/],
    [/(^|\.)reddit\.com$/, /^\/(r|user)\/[^/]+\/comments\/\w+/],
    [/(^|\.)twitch\.tv$/, /^\/(videos\/\d+|[^/]+\/clip\/)/],
    [/(^|\.)threads\.(net|com)$/, /^\/@[^/]+\/post\//],
    [/(^|\.)bsky\.app$/, /^\/profile\/[^/]+\/post\//],
    [/(^|\.)pinterest\.[a-z.]+$/, /^\/pin\/\d+/],
    [/(^|\.)(vk|vkvideo)\.(com|ru)$/, /^\/(video|clip)-?\d+_\d+/],
    [/(^|\.)dailymotion\.com$/, /^\/video\/\w+/],
    [/(^|\.)9gag\.com$/, /^\/gag\/\w+/],
  ];
  const post = POSTS.find(([site]) => site.test(host))?.[1];
  const isPost = (url) => post && url.origin === location.origin && post.test(url.pathname + url.search);

  function linkFor(video) {
    if (!post) return "";
    if (isPost(location)) return location.href;
    let node = video;
    for (let i = 0; i < 30 && node; i++) {
      node = node.parentNode || node.host;
      if (!node?.querySelectorAll || node === document.body || node === document) break;
      if (node.querySelectorAll("video").length > 1) break; // now it holds other posts too
      const tiktok = /^xgwrapper-\d+-(\d{15,})$/.exec(node.id || "");
      if (tiktok) return `https://www.tiktok.com/@_/video/${tiktok[1]}`;
      for (const a of node.querySelectorAll("a[href]")) if (isPost(a)) return a.href;
      const own = node.getAttribute?.("permalink"); // Reddit
      if (own) {
        const url = new URL(own, location.href);
        if (isPost(url)) return url.href;
      }
    }
    return "";
  }

  const rootOf = (el) => (globalThis.chrome?.dom?.openOrClosedShadowRoot && el instanceof HTMLElement ? chrome.dom.openOrClosedShadowRoot(el) : el.shadowRoot);

  function videosIn(root, depth = 0) {
    const found = [...root.querySelectorAll("video")];
    if (depth < 4) {
      // Players built as a custom element keep their video in a separate tree.
      for (const el of root.querySelectorAll("*")) {
        if (!el.localName.includes("-")) continue;
        const inner = rootOf(el);
        if (inner) found.push(...videosIn(inner, depth + 1));
      }
    }
    return found;
  }

  const describe = (video) => ({
    link: linkFor(video),
    src: /^https?:/.test(video.currentSrc) ? video.currentSrc : "",
    length: Number.isFinite(video.duration) ? video.duration : 0,
  });

  function big(video) {
    const r = video.getBoundingClientRect();
    return r.width >= 160 && r.height >= 90 && getComputedStyle(video).visibility !== "hidden" ? r : null;
  }

  // For the window under the toolbar icon
  globalThis.videoIndiriciLook = () => {
    const best = videosIn(document)
      .map((v) => ({ v, r: big(v) }))
      .filter((x) => x.r && (x.v.readyState > 0 || x.v.currentSrc))
      .map((x) => ({ v: x.v, area: x.r.width * x.r.height * (x.v.paused ? 1 : 4) })) // the playing one counts more
      .sort((a, b) => b.area - a.area)[0];
    return best && { ...describe(best.v), area: best.area, frame: location.href };
  };

  // ---------- The button ----------
  let holder, button, target, hideTimer = 0;

  function make() {
    holder = document.createElement("video-indirici");
    holder.style.cssText = "all:initial;position:fixed;z-index:2147483647;display:none";
    const root = holder.attachShadow({ mode: "open" });
    const style = new CSSStyleSheet();
    style.replaceSync(`
      button { all:unset; box-sizing:border-box; padding:7px 14px; border-radius:6px; font:600 13px/1.2 "Segoe UI",sans-serif; color:#fff;
        background:rgba(10,99,201,.94); box-shadow:0 1px 6px rgba(0,0,0,.35); cursor:pointer; white-space:nowrap; }
      button:hover { background:#084fa0; }
      button:focus-visible { outline:2px solid #fff; }`);
    root.adoptedStyleSheets = [style];
    button = document.createElement("button");
    button.type = "button";
    button.title = "Video İndirici ile indir";
    button.textContent = "İndir";
    root.append(button);
    // The player must not take the click as play or pause.
    for (const type of ["pointerdown", "pointerup", "mousedown", "mouseup", "touchstart", "touchend", "dblclick", "keydown", "keyup"]) {
      holder.addEventListener(type, (e) => e.stopPropagation());
    }
    button.addEventListener("click", async (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (!e.isTrusted || button.dataset.busy || !target) return; // only a person may start a download, not the page
      button.dataset.busy = "1";
      button.textContent = "Gönderiliyor…";
      let text = "Olmadı";
      try {
        const result = await chrome.runtime.sendMessage({ type: "grab", seen: describe(target) });
        if (result?.ok) text = "Gönderildi ✓";
      } catch {
        text = "Sayfayı yenile"; // the extension was updated while this page was open
      }
      button.textContent = text;
      setTimeout(() => {
        button.textContent = "İndir";
        delete button.dataset.busy;
      }, 2500);
    });
  }

  function place() {
    const r = target?.isConnected && big(target);
    if (!r) return hide();
    holder.style.top = Math.max(4, r.top + 10) + "px";
    holder.style.right = Math.max(4, document.documentElement.clientWidth - Math.min(r.right, document.documentElement.clientWidth) + 10) + "px";
  }

  function hideSoon() {
    hideTimer ||= setTimeout(hide, 700);
  }

  function stay() {
    clearTimeout(hideTimer);
    hideTimer = 0;
  }

  function hide() {
    hideTimer = 0;
    if (button?.dataset.busy) return hideSoon();
    if (holder) holder.style.display = "none";
    target = null;
  }

  function under(x, y) {
    let best, size = Infinity;
    for (const v of known) {
      const r = v.isConnected && big(v);
      if (r && x >= r.left && x <= r.right && y >= r.top && y <= r.bottom && r.width * r.height < size) [best, size] = [v, r.width * r.height];
    }
    return best;
  }

  let known = [], looked = 0, last = 0;
  addEventListener("pointermove", (e) => {
    const now = performance.now();
    if (now - last < 120) return;
    last = now;
    if (holder && e.composedPath().includes(holder)) return stay();
    if (now - looked > 1500) {
      looked = now;
      known = videosIn(document);
    }
    const video = known.length ? under(e.clientX, e.clientY) : null;
    if (!video) {
      if (target) hideSoon();
      return;
    }
    stay();
    if (!holder) make();
    if (!button.dataset.busy) target = video;
    // In full screen only what is inside the full-screen element can be seen.
    const parent = document.fullscreenElement && document.fullscreenElement.localName !== "video" ? document.fullscreenElement : document.documentElement;
    if (holder.parentNode !== parent) parent.append(holder);
    holder.style.display = "block";
    place();
  }, { capture: true, passive: true });
  addEventListener("scroll", () => target && place(), { capture: true, passive: true });
  document.documentElement.addEventListener("pointerleave", () => target && hideSoon());
})();
