const token = document.getElementById("token");
const quality = document.getElementById("quality");
const login = document.getElementById("login");
const result = document.getElementById("result");

chrome.storage.local.get(["token", "quality", "login"]).then((saved) => {
  token.value = saved.token || "";
  quality.value = saved.quality || "";
  login.checked = Boolean(saved.login);
});

document.getElementById("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const code = token.value.trim();
  // Chrome asks the user before the extension may read cookies.
  if (login.checked) login.checked = await chrome.permissions.request({ permissions: ["cookies"] }).catch(() => false);
  else await chrome.permissions.remove({ permissions: ["cookies"] }).catch(() => {});
  await chrome.storage.local.set({ token: code, quality: quality.value, login: login.checked });
  result.className = "";
  result.textContent = "Deneniyor…";
  const answer = await chrome.runtime.sendMessage({ type: "test", token: code });
  result.className = answer.ok ? "good" : "bad";
  result.textContent = answer.text;
});
