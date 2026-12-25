// Sends the link of a video to the program on this computer.
const APP = "http://127.0.0.1:48163";

const SITES = /^https:\/\/((www|m)\.youtube\.com|x\.com|twitter\.com)\//;
const VIDEO = [
  /^https:\/\/(www|m)\.youtube\.com\/(watch\?(.*&)?v=|shorts\/|live\/)[\w-]{11}/,
  /^https:\/\/(x|twitter)\.com\/[^/]+\/status\/\d+/,
];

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
async function send(url) {
  const { token = "", quality = "" } = await chrome.storage.local.get(["token", "quality"]);
  if (!token) return { ok: false, setup: true, text: "Önce programın kodunu eklentiye gir." };
  let answer;
  try {
    answer = await call("/download", { url, quality }, token);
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
  if (SITES.test(tab.url || "")) {
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: toast, args: [result.text, result.ok] }).catch(() => {});
  }
  if (result.setup) await chrome.runtime.openOptionsPage();
}

chrome.action.onClicked.addListener(async (tab) => {
  const url = tab.url || "";
  if (!VIDEO.some((v) => v.test(url))) {
    await show(tab, { ok: false, text: "Bu sayfada tek bir video açık değil. Videoyu ya da gönderiyi açıp tekrar bas." });
    return;
  }
  await show(tab, await send(url));
});

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.id !== chrome.runtime.id) return;
  if (message.type === "download" && sender.tab) {
    send(String(message.url)).then((result) => {
      reply(result); // first, so the button never waits for the rest
      return show(sender.tab, result);
    });
    return true;
  }
  if (message.type === "test") {
    test(String(message.token)).then(reply);
    return true;
  }
});

chrome.runtime.onInstalled.addListener(({ reason }) => {
  if (reason === "install") chrome.runtime.openOptionsPage();
});
