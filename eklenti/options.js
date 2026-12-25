const token = document.getElementById("token");
const quality = document.getElementById("quality");
const result = document.getElementById("result");

chrome.storage.local.get(["token", "quality"]).then((saved) => {
  token.value = saved.token || "";
  quality.value = saved.quality || "";
});

document.getElementById("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const code = token.value.trim();
  await chrome.storage.local.set({ token: code, quality: quality.value });
  result.className = "";
  result.textContent = "Deneniyor…";
  const answer = await chrome.runtime.sendMessage({ type: "test", token: code });
  result.className = answer.ok ? "good" : "bad";
  result.textContent = answer.text;
});
