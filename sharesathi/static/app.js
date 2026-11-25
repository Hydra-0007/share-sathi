"use strict";

// Market Now page. Reads /api/market-now every 30 seconds and redraws.

const REFRESH_MS = 30_000;
const TZ = "Asia/Kolkata";

const num2 = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const num0 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const clockFmt = new Intl.DateTimeFormat("en-IN", {
  timeZone: TZ, hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});
const dayTimeFmt = new Intl.DateTimeFormat("en-IN", {
  timeZone: TZ, weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true,
});
const shortFmt = new Intl.DateTimeFormat("en-IN", {
  timeZone: TZ, day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true,
});
const timeFmt = new Intl.DateTimeFormat("en-IN", { timeZone: TZ, hour: "numeric", minute: "2-digit", hour12: true });
const dateKeyFmt = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" });

let state = null; // the last good reply from the app
let connectionError = null;
let eventRefreshFor = null; // next_event_at that already triggered a refresh
let refreshTimer = null;
let refreshing = false;

// ---------- small helpers ----------

function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "style") Object.assign(node.style, value);
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === undefined || child === null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function trend(value) {
  if (value > 0) return "up";
  if (value < 0) return "down";
  return "flat";
}

function signed(value) {
  if (value === null || value === undefined) return "–";
  const sign = value > 0 ? "+" : value < 0 ? "−" : "";
  return sign + num2.format(Math.abs(value));
}

function pctText(value) {
  return value === null || value === undefined ? "–" : `${signed(value)}%`;
}

function money(value) {
  return value === null || value === undefined ? "–" : num2.format(value);
}

function crore(value) {
  if (value === null || value === undefined) return "–";
  return `₹${value >= 100 ? num0.format(value) : num2.format(value)} Cr`;
}

function duration(ms) {
  const total = Math.max(0, Math.floor(ms / 1000));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${String(minutes).padStart(2, "0")}m`;
  return `${minutes}m ${String(seconds).padStart(2, "0")}s`;
}

function empty(text) {
  return h("p", { class: "empty" }, text);
}

// ---------- data ----------

async function refresh() {
  if (refreshing) return; // one request at a time
  refreshing = true;
  clearTimeout(refreshTimer);
  try {
    const response = await fetch("/api/market-now", { cache: "no-store", signal: AbortSignal.timeout(10_000) });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state = await response.json();
    connectionError = null;
    renderAll();
  } catch (error) {
    connectionError =
      "Share Sathi app se connection nahi ho raha. Kya start.bat wali window band ho gayi? Use dobara chalao.";
    renderWarnings();
    renderStatus();
  } finally {
    refreshing = false;
  }
  // Right after the app starts, NSE data takes a few seconds, so ask again soon.
  const waiting = !state || !state.indices || !state.market;
  refreshTimer = setTimeout(refresh, waiting ? 3_000 : REFRESH_MS);
}

// ---------- drawing ----------

function renderAll() {
  renderStatus();
  renderWarnings();
  renderIndices();
  renderBreadth();
  renderStockTable("gainers", state.market?.gainers, false);
  renderStockTable("losers", state.market?.losers, false);
  renderStockTable("active", state.market?.active, true);
  renderSectors();
  renderTimes();
}

function renderStatus() {
  const box = document.getElementById("status");
  if (!state) {
    box.className = "status status-loading";
    box.textContent = connectionError ? "App se connection nahi" : "Loading…";
    return;
  }
  const status = state.status;
  const nextAt = new Date(status.next_event_at);
  const left = nextAt.getTime() - Date.now();
  if (left <= 0 && eventRefreshFor !== status.next_event_at) {
    eventRefreshFor = status.next_event_at; // the market just opened or closed
    refresh();
  }

  const labels = { open: "MARKET OPEN", pre_open: "PRE-OPEN", closed: "MARKET CLOSED" };
  const parts = [];
  if (status.phase === "open") {
    parts.push(`closes in ${duration(left)}`);
  } else if (status.phase === "pre_open") {
    parts.push(`opens in ${duration(left)}`);
  } else {
    const opensToday = dateKeyFmt.format(nextAt) === dateKeyFmt.format(new Date());
    if (opensToday) {
      parts.push(`opens today at ${timeFmt.format(nextAt)}`);
    } else {
      parts.push(status.reason, `opens ${dayTimeFmt.format(nextAt)}`);
    }
    parts.push(`in ${duration(left)}`);
  }
  box.className = `status status-${status.phase}`;
  box.replaceChildren(h("strong", {}, labels[status.phase] || status.phase), ` · ${parts.join(" · ")}`);
}

function renderWarnings() {
  const items = [];
  if (connectionError) items.push(h("div", { class: "warning error" }, connectionError));
  for (const text of state?.warnings ?? []) items.push(h("div", { class: "warning" }, text));
  document.getElementById("warnings").replaceChildren(...items);
}

function renderIndices() {
  const box = document.getElementById("indices");
  const rows = state.indices?.key ?? [];
  if (!rows.length) {
    box.replaceChildren(empty("Index data abhi nahi aaya."));
    return;
  }
  box.replaceChildren(
    ...rows.map((row) => {
      // A rising VIX means more fear, so its card is not coloured like a gain.
      const isVix = row.name === "INDIA VIX";
      const dir = isVix ? "flat" : trend(row.change);
      return h(
        "article",
        { class: `card ${dir}` },
        h("div", { class: "card-name" }, row.label),
        h("div", { class: "card-value" }, money(row.last)),
        h("div", { class: `card-change ${dir}-text` }, `${signed(row.change)} (${pctText(row.pct)})`),
        h(
          "div",
          { class: "card-range" },
          h("span", {}, "Day range"),
          h("span", {}, `${money(row.low)} – ${money(row.high)}`),
        ),
        isVix ? h("div", { class: "card-note" }, "Dar ka meter: upar = dar zyada") : null,
      );
    }),
  );
}

function renderBreadth() {
  const box = document.getElementById("breadth");
  const breadth = state.market?.breadth;
  if (!breadth || !breadth.total) {
    box.replaceChildren(empty("Share data abhi nahi aaya."));
    return;
  }
  const share = (count) => (count / breadth.total) * 100;
  const ratio = breadth.declines ? num2.format(breadth.advances / breadth.declines) : "–";
  const upShare = share(breadth.advances);
  let mood = "Mila-jula market: na zyada upar, na zyada neeche";
  if (upShare >= 60) mood = "Zyadatar share upar hain";
  else if (upShare <= 40) mood = "Zyadatar share neeche hain";

  const stat = (label, value, cls) =>
    h("div", {}, h("div", { class: `big ${cls}` }, value), h("div", { class: "hint" }, label));

  box.replaceChildren(
    h(
      "div",
      { class: "breadth-numbers" },
      stat("Upar (advances)", num0.format(breadth.advances), "up-text"),
      stat("Neeche (declines)", num0.format(breadth.declines), "down-text"),
      stat("Koi badlav nahi", num0.format(breadth.unchanged), "flat-text"),
      stat("A/D ratio", ratio, ""),
    ),
    h(
      "div",
      {
        class: "bar",
        role: "img",
        "aria-label": `${breadth.advances} up, ${breadth.unchanged} unchanged, ${breadth.declines} down`,
      },
      h("div", { class: "seg-up", style: { width: `${share(breadth.advances)}%` } }),
      h("div", { class: "seg-flat", style: { width: `${share(breadth.unchanged)}%` } }),
      h("div", { class: "seg-down", style: { width: `${share(breadth.declines)}%` } }),
    ),
    h(
      "p",
      { class: "breadth-note" },
      `${mood} (${num0.format(upShare)}% upar). Aaj trade hue ${num0.format(breadth.total)} shares` +
        (state.market.etfs_excluded ? ", ETF chhod ke." : "."),
    ),
  );
}

function renderStockTable(id, rows, showValue) {
  const box = document.getElementById(id);
  if (!rows || !rows.length) {
    box.replaceChildren(empty("Abhi data nahi hai."));
    return;
  }
  const head = h(
    "tr",
    {},
    h("th", {}, "Share"),
    h("th", { class: "num" }, "Price ₹"),
    h("th", { class: "num" }, "Change"),
    showValue ? h("th", { class: "num" }, "Traded") : null,
  );
  const body = rows.map((row) =>
    h(
      "tr",
      {},
      h(
        "td",
        {},
        h("span", { class: "sym" }, row.symbol),
        row.name ? h("span", { class: "company", title: row.name }, row.name) : null,
      ),
      h("td", { class: "num" }, money(row.ltp)),
      h("td", { class: "num" }, h("span", { class: `pill ${trend(row.pct)}` }, pctText(row.pct))),
      showValue ? h("td", { class: "num" }, crore(row.value_cr)) : null,
    ),
  );
  box.replaceChildren(h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, head), h("tbody", {}, body))));
}

function renderSectors() {
  const box = document.getElementById("sectors");
  const rows = state.indices?.sectors ?? [];
  if (!rows.length) {
    box.replaceChildren(empty("Sector data abhi nahi aaya."));
    return;
  }
  box.replaceChildren(
    ...rows.map((row) => {
      const strength = Math.min(Math.abs(row.pct) / 3, 1); // full colour at 3% or more
      const hue = row.pct >= 0 ? 145 : 0;
      const saturation = row.pct === 0 ? 0 : 60;
      const lightness = 94 - strength * 52;
      return h(
        "div",
        {
          class: "tile",
          title: `${row.name}: ${money(row.last)}`,
          style: {
            background: `hsl(${hue}, ${saturation}%, ${lightness}%)`,
            color: lightness < 62 ? "#ffffff" : "#1c2430",
          },
        },
        h("div", { class: "tile-name" }, row.label),
        h("div", { class: "tile-pct" }, pctText(row.pct)),
      );
    }),
  );
}

function renderTimes() {
  const parts = [];
  if (state.indices?.nse_time) parts.push(`Index data: ${shortFmt.format(new Date(state.indices.nse_time))}`);
  if (state.market?.nse_time) parts.push(`Share data: ${shortFmt.format(new Date(state.market.nse_time))}`);
  const checked = [state.feeds.indices.fetched_at, state.feeds.market.fetched_at].filter(Boolean).sort().pop();
  if (checked) parts.push(`NSE se aakhri baar liya: ${clockFmt.format(new Date(checked))}`);
  document.getElementById("data-times").textContent = parts.length ? `${parts.join(" · ")} (IST)` : "";
}

// ---------- start ----------

function tick() {
  document.getElementById("clock").textContent = clockFmt.format(new Date());
  renderStatus();
}

tick();
setInterval(tick, 1000);
refresh();
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refresh();
});
