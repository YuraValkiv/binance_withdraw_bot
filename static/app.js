const binanceBtn = document.querySelector("#binanceBtn");
const modalShade = document.querySelector("#modalShade");
const closeModal = document.querySelector("#closeModal");
const binanceForm = document.querySelector("#binanceForm");
const fileInput = document.querySelector("#addressFile");
const addressPreview = document.querySelector("#addressPreview");
const loadTextarea = document.querySelector("#loadTextarea");
const startBtn = document.querySelector("#startBtn");
const stopBtn = document.querySelector("#stopBtn");
const logBox = document.querySelector("#logBox");
const runBadge = document.querySelector("#runBadge");
const addressBadge = document.querySelector("#addressBadge");
const processedText = document.querySelector("#processedText");
const progressBar = document.querySelector("#progressBar");
const binanceSummary = document.querySelector("#binanceSummary");
const liveWarning = document.querySelector("#liveWarning");
const coinInput = document.querySelector("[name='coin']");
const networkSelect = document.querySelector("[name='network']");
let settingsHydrated = false;

const runInputs = [
  ...document.querySelectorAll(".controls input, .controls select"),
  fileInput,
  addressPreview,
  loadTextarea,
  binanceBtn,
];

function openModal() {
  modalShade.hidden = false;
}

function closeBinanceModal() {
  modalShade.hidden = true;
}

async function api(path, payload = null) {
  const options = payload
    ? {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-App-Token": window.APP_TOKEN || "" },
        body: JSON.stringify(payload),
      }
    : {};
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok || data.ok === false) {
    throw new Error(data.error || `Request failed: ${response.status}`);
  }
  return data;
}

function runSettings() {
  const amountMin = document.querySelector("[name='amount_min']").value;
  const amountMax = document.querySelector("[name='amount_max']").value;
  const delayMin = Number(document.querySelector("[name='delay_min']").value);
  const delayMax = Number(document.querySelector("[name='delay_max']").value);
  const delayUnit = document.querySelector("[name='delay_unit']").value;
  return {
    amount_min: amountMin,
    amount_max: amountMax,
    amount_decimals: 2,
    delay_min: delayMin,
    delay_max: delayMax,
    delay_unit: delayUnit,
    address_mode: "sequential",
    dry_run: false,
  };
}

function binanceSettings() {
  const data = Object.fromEntries(new FormData(binanceForm).entries());
  return {
    api_key: data.api_key || "",
    api_secret: data.api_secret || "",
    coin: data.coin || "USDT",
    network: data.network || "BSC",
  };
}

function setNamedValue(name, value) {
  const element = document.querySelector(`[name='${name}']`);
  if (element && value !== undefined && value !== null) {
    element.value = value;
  }
}

function hydrateSettings(settings) {
  if (settingsHydrated) return;
  setNamedValue("amount_min", settings.amount_min || "110");
  setNamedValue("amount_max", settings.amount_max || "130");
  setNamedValue("delay_min", settings.delay_min ?? 500);
  setNamedValue("delay_max", settings.delay_max ?? 2000);
  setNamedValue("delay_unit", settings.delay_unit || "seconds");
  setNamedValue("api_key", settings.api_key || "");
  setNamedValue("api_secret", settings.api_secret || "");
  setNamedValue("coin", settings.coin || "USDT");
  settingsHydrated = true;
  loadNetworks(settings.network || "BSC");
}

function fillNetworks(networks, preferred) {
  const current = preferred || networkSelect.value || "BSC";
  networkSelect.innerHTML = "";
  if (!networks.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "No networks loaded";
    networkSelect.appendChild(option);
    networkSelect.value = "";
    return;
  }
  for (const item of networks) {
    const option = document.createElement("option");
    option.value = item.network;
    option.textContent = `${item.network} · ${item.name || item.network}`;
    networkSelect.appendChild(option);
  }
  const values = new Set(networks.map((item) => item.network));
  networkSelect.value = values.has(current) ? current : (networks[0]?.network || "");
}

async function loadNetworks(preferred = null) {
  const coin = (coinInput.value || "USDT").trim().toUpperCase();
  if (!coin) return;
  networkSelect.disabled = true;
  try {
    const data = await api(`/api/networks?coin=${encodeURIComponent(coin)}`);
    fillNetworks(data.networks || [], preferred);
  } catch (error) {
    fillNetworks([], preferred);
  } finally {
    networkSelect.disabled = false;
  }
}

async function saveRunSettings() {
  await api("/api/settings", runSettings());
}

async function saveBinanceSettings() {
  await api("/api/settings", binanceSettings());
}

async function loadAddresses(content) {
  await api("/api/load-addresses", { content });
  await refreshState();
}

binanceBtn.addEventListener("click", () => {
  openModal();
  loadNetworks(networkSelect.value || "BSC");
});

closeModal.addEventListener("click", () => {
  closeBinanceModal();
});

modalShade.addEventListener("click", (event) => {
  if (event.target === modalShade) closeBinanceModal();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !modalShade.hidden) {
    closeBinanceModal();
  }
});

binanceForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await saveBinanceSettings();
    closeBinanceModal();
    await refreshState();
  } catch (error) {
    alert(error.message);
  }
});

coinInput.addEventListener("change", () => {
  coinInput.value = (coinInput.value || "USDT").trim().toUpperCase();
  loadNetworks();
});

fileInput.addEventListener("change", async () => {
  const file = fileInput.files[0];
  if (!file) return;
  const text = await file.text();
  addressPreview.value = text;
  try {
    await loadAddresses(text);
  } catch (error) {
    alert(error.message);
  }
});

loadTextarea.addEventListener("click", async () => {
  try {
    await loadAddresses(addressPreview.value);
  } catch (error) {
    alert(error.message);
  }
});

startBtn.addEventListener("click", async () => {
  try {
    await saveRunSettings();
    await api("/api/start", {});
    await refreshState();
  } catch (error) {
    alert(error.message);
  }
});

stopBtn.addEventListener("click", async () => {
  try {
    await api("/api/stop", {});
    await refreshState();
  } catch (error) {
    alert(error.message);
  }
});

function setLocked(running) {
  for (const element of runInputs) {
    element.disabled = running;
  }
  document.querySelector(".file-btn").classList.toggle("disabled", running);
  startBtn.disabled = running;
  stopBtn.disabled = !running;
}

function applyState(state) {
  runBadge.textContent = state.running ? "Running" : "Idle";
  runBadge.classList.toggle("running", state.running);
  addressBadge.textContent = `${state.addresses.length} loaded`;
  processedText.textContent = `${state.processed} / ${state.addresses.length}`;
  const percent = state.addresses.length ? Math.round((state.processed / state.addresses.length) * 100) : 0;
  progressBar.style.width = `${percent}%`;
  logBox.textContent = state.logs.join("\n");
  logBox.scrollTop = logBox.scrollHeight;

  const settings = state.settings;
  hydrateSettings(settings);
  binanceSummary.textContent = `${settings.coin || "USDT"} · ${settings.network || "BSC"} · ${settings.api_key || "key not set"}`;
  liveWarning.textContent = "LIVE withdrawals enabled";
  liveWarning.classList.add("live");
  setLocked(state.running);
}

async function refreshState() {
  const state = await api("/api/state");
  applyState(state);
}

setLocked(false);
setInterval(refreshState, 1500);
refreshState().catch(() => {});


