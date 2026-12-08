const LEVELS = {
  ok: "норма",
  warning: "внимание",
  critical: "авария",
  offline: "нет связи",
};

const COLORS = ["#1f4b3a", "#8a5a10", "#3d6f8f", "#8e2d2d", "#5c5348"];
const RANGES = [1, 5, 15, 60, 360, 1440];
const REFRESHES = [1000, 5000, 30000, 60000];

const charts = new Map();
let devices = [];
let currentDevice = "";
let detailChart = null;
let detailSignature = "";
let busy = false;
let timer = 0;

const view = {
  device: "",
  minutes: 15,
  refreshMs: 5000,
  openMetric: null,
  metrics: new Set(),
};

function showError(text) {
  const node = document.querySelector("#error");
  if (!node) return;
  node.hidden = text === "";
  node.textContent = text;
}

function formatClock(ts, withSeconds) {
  const options = { hour: "2-digit", minute: "2-digit" };
  if (withSeconds) options.second = "2-digit";
  return new Date(ts * 1000).toLocaleTimeString("ru-RU", options);
}

function formatAxis(ts, minutes) {
  const date = new Date(ts * 1000);
  if (minutes >= 360) {
    return date.toLocaleString("ru-RU", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }
  return formatClock(ts, minutes <= 15);
}

function formatValue(metric) {
  if (metric.value === null || metric.value === undefined) return "—";
  if (metric.key === "leak") return metric.value >= 1 ? "протечка" : "сухо";
  const digits = metric.unit === "ppm" || metric.unit === "Вт" ? 0 : 1;
  const text = Number(metric.value).toFixed(digits);
  return metric.unit ? `${text} ${metric.unit}` : text;
}

function formatNumber(value, unit, key) {
  return formatValue({ value, unit, key });
}

function ago(ts) {
  const seconds = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (seconds < 10) return "только что";
  if (seconds < 60) return `${seconds} с назад`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} мин назад`;
  return `${Math.floor(minutes / 60)} ч назад`;
}

function rangeLabel(minutes) {
  if (minutes === 1) return "последняя минута";
  if (minutes === 5) return "последние 5 минут";
  if (minutes === 15) return "последние 15 минут";
  if (minutes === 60) return "последний час";
  if (minutes === 360) return "последние 6 часов";
  return "последние 24 часа";
}

function detailConfig(chosen, minutes) {
  const units = [];
  for (const series of chosen) {
    if (!units.includes(series.unit)) units.push(series.unit);
  }
  const config = chartConfig(COLORS[0], minutes);
  delete config.options.scales.y;
  for (const [index, unit] of units.entries()) {
    config.options.scales[`y${index}`] = {
      type: "linear",
      position: index % 2 === 0 ? "left" : "right",
      title: { display: units.length > 1, text: unit || "значение", color: "#6d665e" },
      ticks: { color: "#6d665e" },
      grid: { color: index === 0 ? "#eeeae2" : "transparent" },
    };
  }
  config.data.datasets = chosen.map((series, index) => ({
    label: series.unit ? `${series.title}, ${series.unit}` : series.title,
    data: pointsOf(series),
    borderColor: COLORS[index % COLORS.length],
    backgroundColor: COLORS[index % COLORS.length],
    tension: 0.25,
    pointRadius: 0,
    borderWidth: 2,
    yAxisID: `y${Math.max(units.indexOf(series.unit), 0)}`,
  }));
  config.options.plugins.legend.display = chosen.length > 1;
  return config;
}

function chartConfig(color, minutes) {
  const now = Date.now() / 1000;
  return {
    type: "line",
    data: {
      datasets: [
        {
          data: [],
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
          type: "linear",
          min: now - minutes * 60,
          max: now,
          ticks: {
            maxTicksLimit: 6,
            maxRotation: 0,
            autoSkip: true,
            color: "#6d665e",
            callback(value) {
              return formatAxis(value, minutes);
            },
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

function pointsOf(series) {
  return series.points.map((point) => ({ x: point.ts, y: point.value }));
}

function applyWindow(chart, seriesList, minutes) {
  const now = Date.now() / 1000;
  chart.options.scales.x.min = now - minutes * 60;
  chart.options.scales.x.max = now;
  chart.options.scales.x.ticks.callback = (value) => formatAxis(value, minutes);
  seriesList.forEach((series, index) => {
    const dataset = chart.data.datasets[index];
    if (!dataset) return;
    dataset.data = pointsOf(series);
  });
  chart.update();
}

function readView() {
  const params = new URLSearchParams(window.location.search);
  const minutes = Number(params.get("range"));
  const refreshMs = Number(params.get("refresh"));
  if (RANGES.includes(minutes)) view.minutes = minutes;
  if (REFRESHES.includes(refreshMs)) view.refreshMs = refreshMs;
  const device = params.get("device");
  if (device) view.device = device;
  const panel = params.get("panel");
  const metrics = (params.get("metrics") || panel || "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  view.openMetric = panel || null;
  view.metrics = new Set(metrics);
}

function writeUrl() {
  const params = new URLSearchParams();
  params.set("device", view.device);
  params.set("range", String(view.minutes));
  params.set("refresh", String(view.refreshMs));
  if (view.openMetric) {
    params.set("panel", view.openMetric);
    params.set("metrics", [...view.metrics].join(","));
  }
  const next = `/?${params}`;
  if (`${window.location.pathname}${window.location.search}` !== next) {
    history.replaceState(null, "", next);
  }
}

function selectedDevice() {
  return devices.find((device) => device.key === view.device) || null;
}

async function loadDevices() {
  if (devices.length === 0) {
    const response = await fetch("/api/devices");
    if (!response.ok) throw new Error("devices");
    devices = await response.json();
  }
  const select = document.querySelector("#device");
  if (select.options.length === 0) {
    for (const device of devices) {
      const option = document.createElement("option");
      option.value = device.key;
      option.textContent = `${device.title} · ${device.place}`;
      select.append(option);
    }
  }
  if (!devices.some((device) => device.key === view.device)) {
    view.device = devices[0] ? devices[0].key : "";
    view.openMetric = null;
    view.metrics = new Set();
  }
  select.value = view.device;
}

async function loadReadings() {
  const response = await fetch(
    `/api/readings?device=${encodeURIComponent(view.device)}&minutes=${encodeURIComponent(view.minutes)}`,
  );
  if (!response.ok) throw new Error("readings");
  return response.json();
}

function resetDashboard() {
  charts.forEach((chart) => chart.destroy());
  charts.clear();
  currentDevice = "";
  document.querySelector("#charts").replaceChildren();
}

function openPanel(metric) {
  view.openMetric = metric;
  view.metrics = new Set([metric]);
  detailSignature = "";
  showDetail();
  writeUrl();
  tickCharts();
}

function closePanel() {
  view.openMetric = null;
  view.metrics = new Set();
  detailSignature = "";
  if (detailChart) {
    detailChart.destroy();
    detailChart = null;
  }
  document.querySelector("#detail").hidden = true;
  document.querySelector("#dashboard").hidden = false;
  resetDashboard();
  writeUrl();
  tickCharts();
}

function showDetail() {
  document.querySelector("#dashboard").hidden = true;
  document.querySelector("#detail").hidden = false;
}

function renderFilters(device) {
  const root = document.querySelector("#metric-filters");
  const signature = device.metrics.map((metric) => metric.key).join(",");
  if (root.dataset.device === `${device.key}:${signature}` && root.childElementCount > 0) {
    for (const button of root.querySelectorAll("button")) {
      button.setAttribute("aria-pressed", String(view.metrics.has(button.dataset.metric)));
    }
    return;
  }
  root.dataset.device = `${device.key}:${signature}`;
  root.replaceChildren();
  for (const metric of device.metrics) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.metric = metric.key;
    button.textContent = metric.unit ? `${metric.title}, ${metric.unit}` : metric.title;
    button.setAttribute("aria-pressed", String(view.metrics.has(metric.key)));
    button.addEventListener("click", () => toggleMetric(metric.key));
    root.append(button);
  }
}

function toggleMetric(metric) {
  if (view.metrics.has(metric)) {
    if (view.metrics.size === 1) return;
    view.metrics.delete(metric);
  } else {
    view.metrics.add(metric);
  }
  if (!view.metrics.has(view.openMetric)) {
    view.openMetric = [...view.metrics][0];
  }
  detailSignature = "";
  writeUrl();
  tickCharts();
}

function renderStats(seriesList) {
  const root = document.querySelector("#stats");
  root.replaceChildren();
  for (const series of seriesList) {
    const values = series.points.map((point) => point.value);
    const card = document.createElement("div");
    card.className = "stat";
    const title = document.createElement("span");
    title.textContent = series.title;
    const value = document.createElement("b");
    if (values.length === 0) {
      value.textContent = "нет точек";
      card.append(title, value);
      root.append(card);
      continue;
    }
    const last = values[values.length - 1];
    const min = Math.min(...values);
    const max = Math.max(...values);
    const avg = values.reduce((sum, item) => sum + item, 0) / values.length;
    value.textContent = formatNumber(last, series.unit, series.metric);
    const extra = document.createElement("span");
    extra.textContent = `мин ${formatNumber(min, series.unit, series.metric)} · макс ${formatNumber(max, series.unit, series.metric)} · среднее ${formatNumber(avg, series.unit, series.metric)}`;
    card.append(title, value, extra);
    root.append(card);
  }
}

function renderDetail(data) {
  const device = selectedDevice();
  if (!device) return;
  const known = new Set(device.metrics.map((metric) => metric.key));
  view.metrics = new Set([...view.metrics].filter((metric) => known.has(metric)));
  if (!view.openMetric || !known.has(view.openMetric)) {
    view.openMetric = null;
    view.metrics = new Set();
    document.querySelector("#detail").hidden = true;
    document.querySelector("#dashboard").hidden = false;
    renderCharts(data);
    return;
  }
  if (!view.metrics.has(view.openMetric)) view.metrics.add(view.openMetric);
  showDetail();
  renderFilters(device);
  const chosen = data.series.filter((series) => view.metrics.has(series.metric));
  const opened = device.metrics.find((metric) => metric.key === view.openMetric);
  const title = document.querySelector("#detail-title");
  title.textContent = opened
    ? `${device.title}: ${opened.unit ? `${opened.title}, ${opened.unit}` : opened.title}`
    : device.title;
  document.querySelector("#detail-note").textContent = `${device.place}, ${rangeLabel(view.minutes)}.`;
  renderStats(chosen);
  const signature = [...view.metrics].join(",");
  if (!detailChart || detailSignature !== signature) {
    if (detailChart) detailChart.destroy();
    detailChart = new Chart(document.querySelector("#detail-canvas"), detailConfig(chosen, view.minutes));
    detailSignature = signature;
  }
  applyWindow(detailChart, chosen, view.minutes);
  detailChart.options.plugins.legend.display = chosen.length > 1;
}

function renderCharts(data) {
  const root = document.querySelector("#charts");
  if (data.series.every((series) => series.points.length === 0)) {
    resetDashboard();
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "Показаний за выбранный период нет";
    root.replaceChildren(empty);
    return;
  }
  if (currentDevice !== data.device) {
    resetDashboard();
    currentDevice = data.device;
  }
  data.series.forEach((series, index) => {
    const existing = charts.get(series.metric);
    if (existing) {
      applyWindow(existing, [series], view.minutes);
      return;
    }
    const card = document.createElement("section");
    card.className = "card panel";
    card.tabIndex = 0;
    card.setAttribute("role", "button");
    const label = series.unit ? `${series.title}, ${series.unit}` : series.title;
    card.setAttribute("aria-label", `Открыть панель ${label}`);
    const title = document.createElement("h2");
    const name = document.createElement("span");
    name.textContent = label;
    const hint = document.createElement("span");
    hint.className = "panel-open";
    hint.textContent = "Открыть";
    title.append(name, hint);
    const canvas = document.createElement("canvas");
    card.append(title, canvas);
    const open = () => openPanel(series.metric);
    card.addEventListener("click", open);
    card.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open();
      }
    });
    root.append(card);
    charts.set(series.metric, new Chart(canvas, chartConfig(COLORS[index % COLORS.length], view.minutes)));
    applyWindow(charts.get(series.metric), [series], view.minutes);
  });
}

async function tickCharts() {
  if (busy) return;
  busy = true;
  try {
    await loadDevices();
    const data = await loadReadings();
    if (view.openMetric) renderDetail(data);
    else {
      document.querySelector("#detail").hidden = true;
      document.querySelector("#dashboard").hidden = false;
      renderCharts(data);
    }
    writeUrl();
    showError("");
  } catch (_error) {
    showError("Не удалось обновить данные");
  } finally {
    busy = false;
  }
}

function schedule() {
  window.clearInterval(timer);
  timer = window.setInterval(tickCharts, view.refreshMs);
}

function initCharts() {
  readView();
  const range = document.querySelector("#range");
  const refresh = document.querySelector("#refresh");
  const device = document.querySelector("#device");
  range.value = String(view.minutes);
  refresh.value = String(view.refreshMs);
  range.addEventListener("change", () => {
    view.minutes = Number(range.value);
    detailSignature = "";
    resetDashboard();
    writeUrl();
    tickCharts();
  });
  refresh.addEventListener("change", () => {
    view.refreshMs = Number(refresh.value);
    writeUrl();
    schedule();
    tickCharts();
  });
  device.addEventListener("change", () => {
    view.device = device.value;
    view.openMetric = null;
    view.metrics = new Set();
    detailSignature = "";
    if (detailChart) {
      detailChart.destroy();
      detailChart = null;
    }
    resetDashboard();
    writeUrl();
    tickCharts();
  });
  document.querySelector("#back").addEventListener("click", closePanel);
  tickCharts();
  schedule();
}

function summaryText(status) {
  const offline = status.devices.filter((item) => item.level === "offline").length;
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
  const online = status.devices.filter((item) => item.level !== "offline").length;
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

async function tickStatus() {
  if (busy) return;
  busy = true;
  try {
    const response = await fetch("/api/status");
    if (!response.ok) throw new Error("status");
    renderStatus(await response.json());
    showError("");
  } catch (_error) {
    showError("Не удалось обновить данные");
  } finally {
    busy = false;
  }
}

if (document.body.dataset.page === "charts") {
  initCharts();
} else if (document.body.dataset.page === "status") {
  tickStatus();
  window.setInterval(tickStatus, 5000);
}
