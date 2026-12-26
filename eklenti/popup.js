const result = document.getElementById("result");
const size = (n) => (n >= 2 ** 30 ? (n / 2 ** 30).toFixed(1).replace(".", ",") + " GB" : n >= 2 ** 20 ? Math.round(n / 2 ** 20) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB");
const NAMES = { HLS: "Yayın (HLS)", DASH: "Yayın (DASH)", Video: "Video dosyası", Ses: "Ses dosyası" };

async function ask(button, message) {
  button.disabled = true;
  result.className = "";
  result.textContent = "Gönderiliyor…";
  const answer = await chrome.runtime.sendMessage(message).catch(() => null);
  button.disabled = false;
  result.className = answer?.ok ? "good" : "bad";
  result.textContent = answer?.text || "Olmadı. Tekrar dene.";
  if (answer?.setup) chrome.runtime.openOptionsPage();
}

(async () => {
  // ?tab= is for the tests, which cannot open the real window under the icon.
  const id = Number(new URLSearchParams(location.search).get("tab"));
  const [active] = id ? [await chrome.tabs.get(id)] : await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = { id: active.id, url: active.url, title: active.title };
  document.getElementById("page").onclick = (e) => ask(e.currentTarget, { type: "page", tab });
  document.getElementById("options").onclick = () => chrome.runtime.openOptionsPage();
  const media = (await chrome.runtime.sendMessage({ type: "list", tab })) || [];
  for (const m of media) {
    const url = new URL(m.url);
    const row = document.createElement("li");
    const text = document.createElement("div");
    const name = document.createElement("b");
    const where = document.createElement("span");
    name.textContent = NAMES[m.kind] + (m.size ? " · " + size(m.size) : "");
    where.textContent = url.hostname + " · " + (url.pathname.split("/").pop() || "").slice(0, 80);
    where.title = m.url;
    text.append(name, where);
    const button = document.createElement("button");
    button.textContent = "İndir";
    button.onclick = () => ask(button, { type: "one", tab, media: m.url });
    row.append(text, button);
    document.getElementById("list").append(row);
  }
  document.getElementById("found").hidden = !media.length;
})();
