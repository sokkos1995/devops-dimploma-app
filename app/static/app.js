const LEVELS = {
  ok: "норма",
  warning: "внимание",
  critical: "авария",
  offline: "нет связи",
};

const COLORS = ["#1f4b3a", "#8a5a10", "#3d6f8f", "#8e2d2d", "#5c5348"];

const charts = new Map();
let currentDevice = "";
let busy = false;

function showError(text) {
  const node = document.querySelector("#error");
  if (!node) return;
  node.hidden = text === "";
  node.textContent = text;
}

function formatTime(ts) {
  return new Date(ts * 1000).toLocaleTimeString("ru-RU", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function formatValue(metric) {
  if (metric.value === null || metric.value === undefined) return "—";
  if (metric.key === "leak") return metric.value >= 1 ? "протечка" : "сухо";
  const digits = metric.unit === "ppm" || metric.unit === "Вт" ? 0 : 1;
  const text = Number(metric.value).toFixed(digits);
  return metric.unit ? `${text} ${metric.unit}` : text;
}

function ago(ts) {
  const seconds = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (seconds < 10) return "только что";
  if (seconds < 60) return `${seconds} с назад`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} мин назад`;
  return `${Math.floor(minutes / 60)} ч назад`;
}

function chartConfig(labels, values, color) {
  return {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          data: values,
          borderColor: color,
          backgroundColor: color,
          tension: 0.25,
          pointRadius: 0,
          borderWidth: 2,
        },
      ],
    },
    options: {
      responsive: true,
      animation: false,
      plugins: { legend: { display: false } },
      scales: {
        x: {
          ticks: {
            maxTicksLimit: 4,
            maxRotation: 0,
            autoSkip: true,
            autoSkipPadding: 16,
            color: "#6d665e",
          },
          grid: { display: false },
        },
        y: {
          ticks: { color: "#6d665e" },
          grid: { color: "#eeeae2" },
        },
      },
    },
  };
}

async function ensureDevices() {
  const select = document.querySelector("#device");
  if (select.options.length > 0) return;
  const response = await fetch("/api/devices");
  if (!response.ok) throw new Error("devices");
  const devices = await response.json();
  for (const device of devices) {
    const option = document.createElement("option");
    option.value = device.key;
    option.textContent = `${device.title} · ${device.place}`;
    select.append(option);
  }
}

function renderCharts(data) {
  const root = document.querySelector("#charts");
  if (data.series.every((series) => series.points.length === 0)) {
    charts.forEach((chart) => chart.destroy());
    charts.clear();
    currentDevice = "";
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "Показаний за выбранный период нет";
    root.replaceChildren(empty);
    return;
  }
  if (currentDevice !== data.device) {
    charts.forEach((chart) => chart.destroy());
    charts.clear();
    root.replaceChildren();
    currentDevice = data.device;
  }
  data.series.forEach((series, index) => {
    const labels = series.points.map((point) => formatTime(point.ts));
    const values = series.points.map((point) => point.value);
    const existing = charts.get(series.metric);
    if (existing) {
      existing.data.labels = labels;
      existing.data.datasets[0].data = values;
      existing.update();
      return;
    }
    const card = document.createElement("section");
    card.className = "card";
    const title = document.createElement("h2");
    title.textContent = series.unit ? `${series.title}, ${series.unit}` : series.title;
    const canvas = document.createElement("canvas");
    card.append(title, canvas);
    root.append(card);
    charts.set(series.metric, new Chart(canvas, chartConfig(labels, values, COLORS[index % COLORS.length])));
  });
}

async function refreshCharts() {
  await ensureDevices();
  const device = document.querySelector("#device").value;
  const hours = document.querySelector("#hours").value;
  const response = await fetch(`/api/readings?device=${encodeURIComponent(device)}&hours=${encodeURIComponent(hours)}`);
  if (!response.ok) throw new Error("readings");
  renderCharts(await response.json());
}

function summaryText(status) {
  const offline = status.devices.filter((device) => device.level === "offline").length;
  if (status.level === "critical") return "Авария";
  if (status.level === "warning") return "Есть замечания";
  if (offline === status.devices.length) return "Нет связи с источниками";
  if (status.level === "offline") return "Часть источников не на связи";
  return "Дом в норме";
}

function renderStatus(status) {
  const summary = document.querySelector("#summary");
  summary.dataset.level = status.level;
  const title = document.createElement("h1");
  title.textContent = summaryText(status);
  const detail = document.createElement("p");
  const online = status.devices.filter((device) => device.level !== "offline").length;
  detail.textContent = `${online} из ${status.devices.length} на связи`;
  summary.replaceChildren(title, detail);

  const cards = document.querySelector("#cards");
  cards.replaceChildren();
  for (const device of status.devices) {
    const card = document.createElement("article");
    card.className = "card";
    card.dataset.level = device.level;
    const head = document.createElement("header");
    const name = document.createElement("h2");
    name.textContent = device.title;
    const place = document.createElement("p");
    place.className = "place";
    place.textContent = device.place;
    const pill = document.createElement("span");
    pill.className = "pill";
    pill.textContent = LEVELS[device.level] || device.level;
    head.append(name, place, pill);

    const list = document.createElement("dl");
    for (const metric of device.metrics) {
      const term = document.createElement("dt");
      term.textContent = metric.title;
      const value = document.createElement("dd");
      value.textContent = formatValue(metric);
      const mark = document.createElement("span");
      mark.className = "metric-level";
      mark.dataset.level = metric.level;
      mark.textContent = LEVELS[metric.level] || metric.level;
      value.append(mark);
      list.append(term, value);
    }
    const updated = document.createElement("p");
    updated.className = "updated";
    updated.textContent = device.updated_at
      ? `Обновлено ${ago(device.updated_at)}`
      : "Показаний ещё не было";
    card.append(head, list, updated);
    cards.append(card);
  }
}

async function refreshStatus() {
  const response = await fetch("/api/status");
  if (!response.ok) throw new Error("status");
  renderStatus(await response.json());
}

async function tick() {
  if (busy) return;
  busy = true;
  try {
    const page = document.body.dataset.page;
    if (page === "charts") await refreshCharts();
    if (page === "status") await refreshStatus();
    showError("");
  } catch (_error) {
    showError("Не удалось обновить данные");
  } finally {
    busy = false;
  }
}

const deviceSelect = document.querySelector("#device");
const hoursSelect = document.querySelector("#hours");
if (deviceSelect) {
  deviceSelect.addEventListener("change", () => {
    charts.forEach((chart) => chart.destroy());
    charts.clear();
    currentDevice = "";
    tick();
  });
}
if (hoursSelect) hoursSelect.addEventListener("change", tick);

tick();
setInterval(tick, 5000);
