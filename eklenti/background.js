// Remembers which videos a page plays and sends the chosen one to the program on this computer.
const APP = "http://127.0.0.1:48163";
const WEB = /^https?:\/\//;

async function call(path, body, token) {
  const response = await fetch(APP + path, {
    method: body ? "POST" : "GET",
    headers: { "X-Token": token, "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
    signal: AbortSignal.timeout(6000),
  });
  return { status: response.status, data: await response.json().catch(() => ({})) };
}

// Returns {ok, text, setup}: what to tell the user.
async function send(video) {
  const { token = "", quality = "", login = false } = await chrome.storage.local.get(["token", "quality", "login"]);
  if (!token) return { ok: false, setup: true, text: "Önce programın kodunu eklentiye gir." };
  const body = { ...video, quality, agent: navigator.userAgent };
  if (login) body.cookies = await cookiesFor([video.url, video.frame, ...(video.media || []).slice(0, 1)]);
  let answer;
  try {
    answer = await call("/download", body, token);
  } catch {
    return { ok: false, text: "Video İndirici programı kapalı. Programı açıp tekrar dene." };
  }
  if (answer.status === 200) return { ok: true, text: answer.data.message || "İndirme başladı" };
  if (answer.status === 401) return { ok: false, setup: true, text: "Kod yanlış. Programın Ayarlar bölümünden kodu yeniden kopyala." };
  return { ok: false, text: answer.data.message || "Program isteği kabul etmedi." };
}

async function test(token) {
  try {
    const { status, data } = await call("/ping", null, token);
    if (status === 200 && data.app === "video-indirici") return { ok: true, text: "Bağlandı. Artık indirebilirsin." };
    if (status === 401) return { ok: false, text: "Kod yanlış. Programdan yeniden kopyala." };
    return { ok: false, text: "48163 numaralı kapıda başka bir program var." };
  } catch {
    return { ok: false, text: "Video İndirici programı kapalı. Programı açıp tekrar dene." };
  }
}

// Only if the user turned it on, and only for the site of the video. Never the Google account: YouTube works without it.
async function cookiesFor(urls) {
  if (!chrome.cookies) return [];
  const found = new Map();
  for (const url of urls) {
    if (!url || !WEB.test(url) || /(^|\.)(youtube(-nocookie)?|google|youtu)\.[a-z.]+$/.test(new URL(url).hostname)) continue;
    for (const c of await chrome.cookies.getAll({ url }).catch(() => [])) {
      found.set(c.domain + c.path + c.name, { name: c.name, value: c.value, domain: c.domain, path: c.path, secure: c.secure });
    }
  }
  return [...found.values()];
}

// ---------- The videos each tab has played ----------

const LIMIT = 40;
const key = (tabId) => "m" + tabId;
let queue = Promise.resolve(); // one change after the other
const change = (work) => (queue = queue.then(work).catch(() => {}));
const mediaOf = async (tabId) => (await queue, (await chrome.storage.session.get(key(tabId)))[key(tabId)] || []);

function kindOf(details) {
  const header = (name) => details.responseHeaders?.find((h) => h.name.toLowerCase() === name)?.value || "";
  const type = header("content-type").toLowerCase();
  const path = new URL(details.url).pathname.toLowerCase();
  if (type.includes("mpegurl") || path.endsWith(".m3u8")) return { kind: "HLS" };
  if (type.includes("dash+xml") || path.endsWith(".mpd")) return { kind: "DASH" };
  if (details.type !== "media" || type.includes("mp2t")) return null; // the small pieces of a stream
  const size = Number(header("content-range").split("/")[1] || header("content-length")) || 0;
  if (type.startsWith("video/") || /\.(mp4|webm|m4v|mov)$/.test(path)) return { kind: "Video", size };
  if ((type.startsWith("audio/") || /\.(mp3|m4a|ogg)$/.test(path)) && size > 300_000) return { kind: "Ses", size };
  return null;
}

chrome.webRequest.onHeadersReceived.addListener(
  (details) => {
    if (details.tabId < 0 || details.statusCode < 200 || details.statusCode > 299) return;
    const found = kindOf(details);
    if (!found) return;
    change(async () => {
      const name = key(details.tabId);
      const list = (await chrome.storage.session.get(name))[name] || [];
      if (list.some((m) => m.url === details.url)) return;
      list.unshift({ url: details.url, frameId: details.frameId, ...found }); // newest first
      await chrome.storage.session.set({ [name]: list.slice(0, LIMIT) });
    });
  },
  { urls: ["http://*/*", "https://*/*"], types: ["media", "xmlhttprequest", "object", "other"] },
  ["responseHeaders"],
);
const forget = (tabId) => change(() => chrome.storage.session.remove(key(tabId)));
chrome.webRequest.onBeforeRequest.addListener((d) => void forget(d.tabId), { urls: ["http://*/*", "https://*/*"], types: ["main_frame"] });
chrome.tabs.onRemoved.addListener(forget);

// seen: {link, src, length} from the page's own script; it may be missing.
async function describe(tab, frameId, frameUrl, seen = {}) {
  const url = seen.link || tab.url;
  const video = { url, title: tab.title || "", length: seen.length || 0, media: [] };
  if (frameId && WEB.test(frameUrl || "") && !seen.link) video.frame = frameUrl;
  if (seen.src) video.media = [seen.src]; // exactly this file is playing
  else {
    const all = await mediaOf(tab.id);
    const near = all.filter((m) => m.frameId === frameId);
    const list = near.length ? near : all;
    const stream = (m) => m.kind === "HLS" || m.kind === "DASH";
    video.media = [...list.filter(stream), ...list.filter((m) => !stream(m))].slice(0, 12).map((m) => m.url);
  }
  return video;
}

async function sendPage(tab) {
  if (!WEB.test(tab.url || "")) return { ok: false, text: "Bu sayfadan indirilemez. Video olan bir web sayfası aç." };
  // The largest player on the page, in whichever frame it is
  const looks = await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, func: () => globalThis.videoIndiriciLook?.() }).catch(() => []);
  const best = looks.filter((l) => l.result?.area).sort((a, b) => b.result.area - a.result.area)[0];
  return send(await describe(tab, best?.frameId ?? 0, best?.result.frame, best?.result));
}

// ---------- Telling the user ----------

function badge(tabId, text, color) {
  chrome.action.setBadgeBackgroundColor({ tabId, color }).catch(() => {});
  chrome.action.setBadgeText({ tabId, text }).catch(() => {});
  setTimeout(() => chrome.action.setBadgeText({ tabId, text: "" }).catch(() => {}), 4000);
}

// Runs inside the page.
function toast(text, ok) {
  document.getElementById("video-indirici-mesaj")?.remove();
  const box = document.createElement("div");
  box.id = "video-indirici-mesaj";
  box.setAttribute("role", "status");
  box.textContent = text;
  box.style.cssText =
    "position:fixed;top:72px;right:20px;z-index:2147483647;max-width:340px;padding:12px 16px;border-radius:8px;" +
    "font:500 14px/1.4 'Segoe UI',sans-serif;color:#fff;box-shadow:0 4px 18px rgba(0,0,0,.35);background:" + (ok ? "#1a7f37" : "#b3261e");
  document.documentElement.append(box);
  setTimeout(() => box.remove(), 5000);
}

async function show(tab, result) {
  badge(tab.id, result.ok ? "✓" : "!", result.ok ? "#1a7f37" : "#b3261e");
  await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: toast, args: [result.text, result.ok] }).catch(() => {});
  if (result.setup) await chrome.runtime.openOptionsPage();
}

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.id !== chrome.runtime.id) return;
  const answer = (work) => {
    work.catch(() => ({ ok: false, text: "Olmadı. Sayfayı yenileyip tekrar dene." })).then((result) => {
      reply(result); // first, so the button never waits for the rest
      if (sender.tab && message.type !== "test") show(sender.tab, result);
    });
    return true;
  };
  if (message.type === "download" && sender.tab) return answer(send({ url: String(message.url) }));
  if (message.type === "grab" && sender.tab) return answer(describe(sender.tab, sender.frameId, sender.url, message.seen).then(send));
  if (sender.url?.startsWith(chrome.runtime.getURL(""))) {
    // From the extension's own pages
    if (message.type === "test") return test(String(message.token)).then(reply), true;
    if (message.type === "page") return sendPage(message.tab).then(reply), true;
    if (message.type === "one") return send({ url: message.tab.url, title: message.tab.title, media: [message.media], only: true }).then(reply), true;
    if (message.type === "list") return mediaOf(message.tab.id).then(reply), true;
  }
});

chrome.runtime.onInstalled.addListener(({ reason }) => {
  if (reason === "install") chrome.runtime.openOptionsPage();
});
