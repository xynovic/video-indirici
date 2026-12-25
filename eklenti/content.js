// Puts an "İndir" button on the video player.
(() => {
  const CLASS = "video-indirici-dugme";
  const isYouTube = location.hostname.endsWith("youtube.com");

  const style = document.createElement("style");
  style.textContent = `
    .${CLASS} { position:absolute; top:12px; right:12px; z-index:60; padding:7px 14px; border:0; border-radius:6px;
      font:600 13px/1.2 "Segoe UI",sans-serif; color:#fff; background:rgba(10,99,201,.92); cursor:pointer; opacity:0; transition:opacity .15s; }
    :hover > .${CLASS}, .${CLASS}:focus-visible, .${CLASS}[data-busy] { opacity:1; }
    .${CLASS}:hover { background:#084fa0; }
    .${CLASS}:focus-visible { outline:2px solid #fff; }
    @media (hover:none) { .${CLASS} { opacity:1; } }`;
  document.documentElement.append(style);

  // The link of the video that belongs to a player, or null if it is not known.
  function linkFor(host) {
    if (isYouTube) {
      return /^\/(watch|shorts\/|live\/)/.test(location.pathname) ? location.href : null;
    }
    // On X the time of a post links to the post itself. A quoted post has no such link, so its video belongs to the outer post.
    const post = host.closest("article");
    const link = post?.querySelector('a[href*="/status/"] time')?.closest("a");
    if (link) return link.href;
    return /\/status\/\d+/.test(location.pathname) ? location.href : null;
  }

  function makeButton(host) {
    const button = document.createElement("button");
    button.className = CLASS;
    button.type = "button";
    button.textContent = "İndir";
    button.title = "Video İndirici ile indir";
    // The player must not take the click as play or pause.
    for (const type of ["pointerdown", "pointerup", "mousedown", "mouseup", "touchstart", "touchend", "dblclick", "keydown", "keyup"]) {
      button.addEventListener(type, (e) => e.stopPropagation());
    }
    button.addEventListener("click", async (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (button.dataset.busy) return;
      const url = linkFor(host);
      button.dataset.busy = "1";
      button.textContent = "Gönderiliyor…";
      let text = "Olmadı";
      try {
        if (url) {
          const result = await chrome.runtime.sendMessage({ type: "download", url });
          if (result?.ok) text = "Gönderildi ✓";
        }
      } catch {
        text = "Sayfayı yenile"; // the extension was updated while this page was open
      }
      button.textContent = text;
      setTimeout(() => {
        button.textContent = "İndir";
        delete button.dataset.busy;
      }, 2500);
    });
    return button;
  }

  function hosts() {
    if (isYouTube) {
      return [...document.querySelectorAll("#movie_player, #shorts-player")].filter((p) => linkFor(p));
    }
    return [...document.querySelectorAll('[data-testid="videoPlayer"], [data-testid="videoComponent"]')]
      .filter((p) => !p.parentElement.closest('[data-testid="videoPlayer"], [data-testid="videoComponent"]'));
  }

  function update() {
    const wanted = new Set(hosts());
    for (const old of document.querySelectorAll("." + CLASS)) if (!wanted.has(old.parentElement)) old.remove();
    for (const host of wanted) {
      if (host.querySelector(":scope > ." + CLASS)) continue;
      if (getComputedStyle(host).position === "static") host.style.position = "relative";
      host.append(makeButton(host));
    }
  }

  // Both sites change the page without loading a new one. Look again at most twice a second.
  let planned = 0;
  const plan = () => {
    planned ||= setTimeout(() => {
      planned = 0;
      update();
    }, 500);
  };
  new MutationObserver(plan).observe(document.documentElement, { childList: true, subtree: true });
  update();
})();
