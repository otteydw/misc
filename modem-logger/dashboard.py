import argparse
import http.server
import json
import os
import socketserver
import threading
import time
from urllib.parse import urlparse

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Live DOCSIS Modem Monitor + Time Series</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<style>
  :root {
    --bg: #0f172a;
    --panel: #1e293b;
    --panel-2: #0b1120;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --border: #334155;
    --ok: #22c55e;
    --warn: #eab308;
    --bad: #ef4444;
    --accent: #38bdf8;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    padding: 16px;
  }
  header {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    margin-bottom: 16px;
    padding-bottom: 12px;
    border-bottom: 1px solid var(--border);
  }
  h1 { margin: 0; font-size: 1.25rem; }
  .meta { color: var(--muted); font-size: 0.9rem; }
  .badge {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.8rem;
    font-weight: 600;
    background: rgba(34, 197, 94, 0.15);
    color: var(--ok);
    border: 1px solid rgba(34, 197, 94, 0.4);
  }
  .badge.warn {
    background: rgba(234, 179, 8, 0.15);
    color: var(--warn);
    border-color: rgba(234, 179, 8, 0.4);
  }
  .badge.bad {
    background: rgba(239, 68, 68, 0.15);
    color: var(--bad);
    border-color: rgba(239, 68, 68, 0.4);
  }
  .grid-kpis {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 12px;
    margin-bottom: 16px;
  }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px;
    margin-bottom: 16px;
  }
  .card .label { font-size: 0.78rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
  .card .value { font-size: 1.2rem; font-weight: 700; margin-top: 4px; }
  .card .sub { font-size: 0.8rem; color: var(--muted); margin-top: 2px; }
  .controls {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 12px;
  }
  .control-group {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }
  select, input[type="datetime-local"], input[type="number"], button {
    background: var(--panel-2);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 6px 10px;
    font-size: 0.85rem;
  }
  input[type="number"] { width: 84px; }
  select, button { cursor: pointer; }
  button:hover { border-color: var(--accent); }
  .hidden { display: none; }
  .chart-box {
    position: relative;
    height: 360px;
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px;
  }
  .chart-box.compact {
    height: 250px;
  }
  .tables {
    display: grid;
    grid-template-columns: 2fr 1fr;
    gap: 16px;
  }
  @media (max-width: 1050px) {
    .tables { grid-template-columns: 1fr; }
  }
  .table-wrap {
    max-height: 420px;
    overflow: auto;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--panel-2);
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.85rem;
  }
  th, td {
    padding: 7px 10px;
    text-align: left;
    border-bottom: 1px solid #1e293b;
    white-space: nowrap;
  }
  th {
    position: sticky;
    top: 0;
    background: #162033;
    color: var(--muted);
    font-weight: 600;
    z-index: 1;
  }
  .ok { color: var(--ok); }
  .warn { color: var(--warn); }
  .bad { color: var(--bad); }
</style>
</head>
<body>
  <header>
    <div>
      <h1 id="title">Waiting for log data...</h1>
      <div class="meta" id="subtitle">Tailing JSONL stream (<span id="sampleCount">0</span> matching samples)</div>
    </div>
    <div>
      <span class="badge" id="statusBadge">Connecting</span>
    </div>
  </header>

  <section class="grid-kpis" id="kpis"></section>

  <section class="card">
    <div class="controls">
      <div class="control-group">
        <label for="metricSelect" class="meta">Metric:</label>
        <select id="metricSelect">
          <option value="ds_power">Downstream Power (dBmV)</option>
          <option value="ds_snr">Downstream SNR (dB)</option>
          <option value="ds_corrected">Downstream Corrected Errors</option>
          <option value="ds_uncorrected">Downstream Uncorrected Errors</option>
          <option value="us_power">Upstream Power (dBmV)</option>
        </select>

        <label for="channelSelect" class="meta">Channel:</label>
        <select id="channelSelect">
          <option value="__ALL__">All Channels</option>
          <option value="__QAM__">QAM Channels Only</option>
          <option value="__OFDM__">OFDM Channels Only</option>
        </select>

        <label for="yMinInput" class="meta">Y Min:</label>
        <input id="yMinInput" type="number" step="any" placeholder="auto" />

        <label for="yMaxInput" class="meta">Y Max:</label>
        <input id="yMaxInput" type="number" step="any" placeholder="auto" />
        <button id="clearYBtn" type="button">Auto Y</button>
      </div>

      <div class="control-group">
        <label class="meta" style="display:flex;align-items:center;gap:6px;cursor:pointer;">
          <input id="showRebootsCb" type="checkbox" checked />
          Reboot Lines
        </label>
        <button id="toggleAllBtn" type="button">Toggle All Series</button>
        <button id="clearHistoryBtn" type="button">Clear Buffer</button>
      </div>
    </div>

    <div class="controls" style="margin-bottom: 14px; padding-top: 8px; border-top: 1px solid var(--border);">
      <div class="control-group">
        <label for="rangeModeSelect" class="meta">Time Range:</label>
        <select id="rangeModeSelect">
          <option value="all">All Loaded</option>
          <option value="after">Live View After X</option>
          <option value="between">Between X and Y</option>
        </select>

        <span id="fromWrap" class="hidden control-group">
          <label for="fromInput" class="meta">From (X):</label>
          <input id="fromInput" type="datetime-local" step="1" />
        </span>

        <span id="toWrap" class="hidden control-group">
          <label for="toInput" class="meta">To (Y):</label>
          <input id="toInput" type="datetime-local" step="1" />
        </span>

        <button id="resetRangeBtn" type="button">Reset Range</button>
      </div>
      <div class="meta" id="rangeSummary">Showing all buffered samples</div>
    </div>

    <div class="chart-box">
      <canvas id="tsChart"></canvas>
    </div>
  </section>

  <section class="card">
    <div class="controls" style="margin-bottom: 10px;">
      <div>
        <h2 style="margin:0; font-size:1rem;">Health &amp; Latency (ms)</h2>
        <div class="meta" id="healthSummary">ICMP / TCP / HTTP latency over time</div>
      </div>
    </div>
    <div class="chart-box compact">
      <canvas id="latencyChart"></canvas>
    </div>
  </section>

  <section class="tables">
    <div class="card" style="margin-bottom:0;">
      <h2 style="margin:0 0 10px 0; font-size:1rem;">Downstream Channels (<span id="dsCount">0</span>)</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>Type</th>
              <th>ID</th>
              <th>Freq (MHz)</th>
              <th>Power (dBmV)</th>
              <th>SNR (dB)</th>
              <th>Corrected</th>
              <th>Uncorrected</th>
            </tr>
          </thead>
          <tbody id="dsBody"></tbody>
        </table>
      </div>
    </div>

    <div class="card" style="margin-bottom:0;">
      <h2 style="margin:0 0 10px 0; font-size:1rem;">Upstream Channels (<span id="usCount">0</span>)</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>Type</th>
              <th>ID</th>
              <th>Freq (MHz)</th>
              <th>Power (dBmV)</th>
              <th>Sym Rate</th>
            </tr>
          </thead>
          <tbody id="usBody"></tbody>
        </table>
      </div>
    </div>
  </section>

<script>
  const MAX_SAMPLES = 2000;
  const GAP_THRESHOLD_MS = 2 * 60 * 1000;
  const FIVE_MIN_MS = 5 * 60 * 1000;
  const FIFTEEN_MIN_MS = 15 * 60 * 1000;
  const HOUR_MS = 60 * 60 * 1000;

  const records = [];
  let channelChart = null;
  let latencyChart = null;
  let allVisible = true;
  let renderTimer = null;
  let activeMinMs = null;
  let activeMaxMs = null;
  let activeReboots = [];

  const METRIC_META = {
    ds_power: { direction: "downstream", field: "power", label: "Power (dBmV)" },
    ds_snr: { direction: "downstream", field: "snr", label: "SNR (dB)" },
    ds_corrected: { direction: "downstream", field: "corrected", label: "Corrected Codewords" },
    ds_uncorrected: { direction: "downstream", field: "uncorrected", label: "Uncorrected Codewords" },
    us_power: { direction: "upstream", field: "power", label: "Upstream Power (dBmV)" }
  };

  function getSystemInfo(rec) {
    return rec?.modem_data?.system_info || rec?.system_info || {};
  }

  function parseUptimeSeconds(uptimeStr) {
    if (typeof uptimeStr !== "string") return null;
    const m = uptimeStr.match(/(\d+)\s+days?\s+(\d+)h:(\d+)m:(\d+)s/i);
    if (!m) return null;
    const days = Number(m[1]);
    const hours = Number(m[2]);
    const mins = Number(m[3]);
    const secs = Number(m[4]);
    return (((days * 24 + hours) * 60) + mins) * 60 + secs;
  }

  function detectReboots(sourceRecords) {
    const show = document.getElementById("showRebootsCb").checked;
    if (!show) return [];

    const markers = [];
    let prevUpSec = null;
    let prevUptimeStr = null;

    for (const rec of sourceRecords) {
      if (typeof rec._ms !== "number" || Number.isNaN(rec._ms)) continue;
      const upSec = rec._uptimeSec;
      const upStr = rec._uptimeStr;

      if (typeof upSec === "number" && !Number.isNaN(upSec)) {
        if (prevUpSec !== null && upSec < prevUpSec) {
          markers.push({
            x: rec._ms,
            rawTs: rec.recorded_at,
            fromUptime: prevUptimeStr,
            toUptime: upStr
          });
        }
        prevUpSec = upSec;
        prevUptimeStr = upStr;
      }
    }
    return markers;
  }

  const rebootMarkerPlugin = {
    id: "rebootMarkerPlugin",
    afterDatasetsDraw(chart) {
      if (!activeReboots.length) return;
      const xScale = chart.scales.x;
      const yScale = chart.scales.y;
      if (!xScale || !yScale) return;

      const ctx = chart.ctx;
      ctx.save();
      ctx.strokeStyle = "rgba(248, 113, 113, 0.95)";
      ctx.fillStyle = "#fca5a5";
      ctx.lineWidth = 2;
      ctx.setLineDash([6, 4]);
      ctx.font = "bold 11px ui-sans-serif, system-ui, sans-serif";

      for (const rb of activeReboots) {
        const px = xScale.getPixelForValue(rb.x);
        if (px < chart.chartArea.left || px > chart.chartArea.right) continue;

        ctx.beginPath();
        ctx.moveTo(px, chart.chartArea.top);
        ctx.lineTo(px, chart.chartArea.bottom);
        ctx.stroke();

        ctx.setLineDash([]);
        ctx.fillText("Reboot", px + 5, chart.chartArea.top + 14);
        ctx.setLineDash([6, 4]);
      }
      ctx.restore();
    }
  };

  function toLocalInputValue(ms) {
    const d = new Date(ms);
    if (Number.isNaN(d.getTime())) return "";
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }

  function formatClockLabel(ms, includeSeconds = false) {
    const d = new Date(ms);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleTimeString([], {
      hour: "numeric",
      minute: "2-digit",
      ...(includeSeconds ? { second: "2-digit" } : {})
    });
  }

  function getRangeBounds() {
    const mode = document.getElementById("rangeModeSelect").value;
    const fromVal = document.getElementById("fromInput").value;
    const toVal = document.getElementById("toInput").value;
    const fromMs = fromVal ? Date.parse(fromVal) : null;
    const toMs = toVal ? Date.parse(toVal) : null;

    return {
      mode,
      fromMs: (fromMs !== null && !Number.isNaN(fromMs)) ? fromMs : null,
      toMs: (toMs !== null && !Number.isNaN(toMs)) ? toMs : null
    };
  }

  function getCustomYBounds() {
    const minRaw = document.getElementById("yMinInput").value;
    const maxRaw = document.getElementById("yMaxInput").value;
    const yMin = minRaw !== "" && Number.isFinite(Number(minRaw)) ? Number(minRaw) : undefined;
    const yMax = maxRaw !== "" && Number.isFinite(Number(maxRaw)) ? Number(maxRaw) : undefined;
    return { yMin, yMax };
  }

  function getFilteredRecords() {
    const { mode, fromMs, toMs } = getRangeBounds();

    return records.filter(rec => {
      if (typeof rec._ms !== "number" || Number.isNaN(rec._ms)) return false;
      if (mode === "after" && fromMs !== null && rec._ms < fromMs) return false;
      if (mode === "between") {
        if (fromMs !== null && rec._ms < fromMs) return false;
        if (toMs !== null && rec._ms > toMs) return false;
      }
      return true;
    });
  }

  function computeAxisBounds(filteredRecords) {
    const { mode, fromMs, toMs } = getRangeBounds();
    let dataMin = Infinity;
    let dataMax = -Infinity;

    for (const rec of filteredRecords) {
      if (typeof rec._ms === "number" && !Number.isNaN(rec._ms)) {
        if (rec._ms < dataMin) dataMin = rec._ms;
        if (rec._ms > dataMax) dataMax = rec._ms;
      }
    }

    let minMs = Number.isFinite(dataMin) ? dataMin : undefined;
    let maxMs = Number.isFinite(dataMax) ? dataMax : undefined;

    if (mode === "after" && fromMs !== null) {
      minMs = fromMs;
      maxMs = Math.max(Number.isFinite(dataMax) ? dataMax : fromMs, Date.now());
    } else if (mode === "between") {
      if (fromMs !== null) minMs = fromMs;
      if (toMs !== null) maxMs = toMs;
    }

    if (minMs !== undefined && maxMs !== undefined && maxMs <= minMs) {
      maxMs = minMs + FIVE_MIN_MS;
    }

    return { minMs, maxMs };
  }

  function updateRangeUI(filtered) {
    const { mode, fromMs, toMs } = getRangeBounds();
    const fromWrap = document.getElementById("fromWrap");
    const toWrap = document.getElementById("toWrap");
    const summary = document.getElementById("rangeSummary");

    fromWrap.classList.toggle("hidden", mode === "all");
    toWrap.classList.toggle("hidden", mode !== "between");

    if (mode === "all") {
      summary.textContent = `Showing all ${filtered.length} buffered samples`;
    } else if (mode === "after") {
      const lbl = fromMs !== null ? new Date(fromMs).toLocaleString() : "(not set)";
      summary.textContent = `Live after ${lbl} (${filtered.length} samples in window)`;
    } else {
      const fLbl = fromMs !== null ? new Date(fromMs).toLocaleString() : "(start)";
      const tLbl = toMs !== null ? new Date(toMs).toLocaleString() : "(end)";
      summary.textContent = `Window ${fLbl} -> ${tLbl} (${filtered.length} samples in window)`;
    }
  }

  function hslColor(index, total) {
    const hue = Math.round((index * 360) / Math.max(total, 1));
    return `hsl(${hue}, 78%, 62%)`;
  }

  function fmtNum(val, digits = 1, fallback = "—") {
    return (typeof val === "number" && Number.isFinite(val)) ? val.toFixed(digits) : fallback;
  }

  function stats(arr) {
    if (!arr.length) return null;
    const min = Math.min(...arr);
    const max = Math.max(...arr);
    const avg = arr.reduce((a, b) => a + b, 0) / arr.length;
    return { min, max, avg };
  }

  function snrClass(snr) {
    if (typeof snr !== "number") return "";
    if (snr >= 33) return "ok";
    if (snr >= 30) return "warn";
    return "bad";
  }

  function dsPowerClass(pwr) {
    if (typeof pwr !== "number") return "";
    if (pwr >= -7 && pwr <= 15) return "ok";
    if (pwr >= -10 && pwr <= 17) return "warn";
    return "bad";
  }

  function channelKey(ch, direction) {
    const type = (ch.channel_type || "").toUpperCase();
    const num = ch.channel_number ?? ch.channel_id ?? "?";
    return `${direction === "downstream" ? "DS" : "US"} #${num} (${type})`;
  }

  function syncChannelDropdown(sourceRecords) {
    const metricKey = document.getElementById("metricSelect").value;
    const meta = METRIC_META[metricKey];
    const select = document.getElementById("channelSelect");
    const prevValue = select.value;

    const seen = new Map();
    for (const rec of sourceRecords) {
      const list = (rec.modem_data && rec.modem_data[meta.direction]) || [];
      for (const ch of list) {
        const key = channelKey(ch, meta.direction);
        if (!seen.has(key)) {
          seen.set(key, (ch.channel_type || "").toLowerCase());
        }
      }
    }

    const options = [
      `<option value="__ALL__">All ${meta.direction === "downstream" ? "Downstream" : "Upstream"} Channels</option>`
    ];
    if (meta.direction === "downstream") {
      options.push(`<option value="__QAM__">QAM Channels Only</option>`);
      options.push(`<option value="__OFDM__">OFDM Channels Only</option>`);
    }
    for (const [key] of seen.entries()) {
      options.push(`<option value="${key}">${key}</option>`);
    }

    select.innerHTML = options.join("");
    if ([...select.options].some(o => o.value === prevValue)) {
      select.value = prevValue;
    } else {
      select.value = "__ALL__";
    }
  }

  function buildTimeScaleOptions(yLabel, minMs, maxMs, showLegend, { yMin = undefined, yMax = undefined, suggestedMax = undefined } = {}) {
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      parsing: false,
      interaction: { mode: "nearest", intersect: false },
      plugins: {
        legend: {
          display: showLegend,
          position: "right",
          labels: {
            color: "#cbd5e1",
            boxWidth: 12,
            font: { size: 11 }
          }
        },
        tooltip: {
          callbacks: {
            title: (items) => {
              if (!items.length) return "";
              const raw = items[0].raw;
              if (raw && raw.rawTs) return raw.rawTs;
              return new Date(items[0].parsed.x).toLocaleString();
            }
          }
        }
      },
      scales: {
        x: {
          type: "linear",
          min: minMs,
          max: maxMs,
          afterBuildTicks: (axis) => {
            if (typeof axis.min !== "number" || typeof axis.max !== "number") return;
            const firstFive = Math.ceil(axis.min / FIVE_MIN_MS) * FIVE_MIN_MS;
            const tickValues = new Set([axis.min]);
            for (let t = firstFive; t <= axis.max; t += FIVE_MIN_MS) {
              tickValues.add(t);
            }
            tickValues.add(axis.max);
            axis.ticks = [...tickValues].sort((a, b) => a - b).map(value => ({ value }));
          },
          ticks: {
            color: "#94a3b8",
            autoSkip: false,
            maxRotation: 0,
            callback: (value) => {
              if (typeof value !== "number") return "";
              if (
                (activeMinMs !== null && Math.abs(value - activeMinMs) < 1) ||
                (activeMaxMs !== null && Math.abs(value - activeMaxMs) < 1)
              ) {
                return formatClockLabel(value, true);
              }
              if (value % FIFTEEN_MIN_MS === 0) {
                return formatClockLabel(value, false);
              }
              return "";
            }
          },
          grid: { color: "rgba(148, 163, 184, 0.12)" }
        },
        y: {
          min: yMin,
          max: yMax,
          suggestedMax,
          title: { display: true, text: yLabel, color: "#94a3b8" },
          ticks: { color: "#94a3b8" },
          grid: { color: "rgba(148, 163, 184, 0.12)" }
        }
      }
    };
  }

  function buildChannelChartData(filteredRecords) {
    const metricKey = document.getElementById("metricSelect").value;
    const channelFilter = document.getElementById("channelSelect").value;
    const meta = METRIC_META[metricKey];

    const descriptors = new Map();
    for (const rec of filteredRecords) {
      const list = (rec.modem_data && rec.modem_data[meta.direction]) || [];
      for (const ch of list) {
        const key = channelKey(ch, meta.direction);
        const ctype = (ch.channel_type || "").toLowerCase();
        if (channelFilter === "__QAM__" && ctype !== "qam") continue;
        if (channelFilter === "__OFDM__" && !ctype.includes("ofdm")) continue;
        if (!channelFilter.startsWith("__") && key !== channelFilter) continue;

        if (!descriptors.has(key)) {
          descriptors.set(key, key);
        }
      }
    }

    const keys = [...descriptors.keys()];
    const datasets = keys.map((key, idx) => {
      const color = hslColor(idx, keys.length);
      const points = [];
      let prevMs = null;

      for (const rec of filteredRecords) {
        const ms = rec._ms;
        if (typeof ms !== "number" || Number.isNaN(ms)) continue;

        if (prevMs !== null && (ms - prevMs) > GAP_THRESHOLD_MS) {
          points.push({ x: prevMs + 1, y: null, rawTs: null });
        }

        const list = (rec.modem_data && rec.modem_data[meta.direction]) || [];
        const match = list.find(ch => channelKey(ch, meta.direction) === key);
        const val = match ? match[meta.field] : null;

        points.push({
          x: ms,
          y: (typeof val === "number" && Number.isFinite(val)) ? val : null,
          rawTs: rec.recorded_at
        });
        prevMs = ms;
      }

      return {
        label: key,
        data: points,
        borderColor: color,
        backgroundColor: color,
        borderWidth: keys.length > 12 ? 1.5 : 2,
        pointRadius: filteredRecords.length > 60 ? 0 : 2.5,
        pointHoverRadius: 4,
        spanGaps: false,
        tension: 0.15
      };
    });

    return { datasets, yLabel: meta.label };
  }

  function buildLatencyChartData(filteredRecords) {
    const seriesSpec = [
      { field: "icmp_latency_ms", label: "ICMP (ms)", color: "#38bdf8" },
      { field: "tcp_latency_ms", label: "TCP (ms)", color: "#a78bfa" },
      { field: "http_latency_ms", label: "HTTP (ms)", color: "#fbbf24" }
    ];

    let nonNullCount = 0;
    const datasets = seriesSpec.map(spec => {
      const points = [];
      let seriesNonNull = 0;
      let prevMs = null;

      for (const rec of filteredRecords) {
        const ms = rec._ms;
        if (typeof ms !== "number" || Number.isNaN(ms)) continue;

        if (prevMs !== null && (ms - prevMs) > GAP_THRESHOLD_MS) {
          points.push({ x: prevMs + 1, y: null, rawTs: null });
        }

        const val = rec.health_info ? rec.health_info[spec.field] : null;
        const numVal = (typeof val === "number" && Number.isFinite(val)) ? val : null;
        if (numVal !== null) {
          nonNullCount++;
          seriesNonNull++;
        }

        points.push({
          x: ms,
          y: numVal,
          rawTs: rec.recorded_at
        });
        prevMs = ms;
      }

      return {
        label: spec.label,
        data: points,
        borderColor: spec.color,
        backgroundColor: spec.color,
        borderWidth: 2,
        pointRadius: seriesNonNull <= 3 ? 4 : (filteredRecords.length > 80 ? 0 : 2.5),
        pointHoverRadius: 5,
        spanGaps: false,
        tension: 0.15
      };
    });

    return { datasets, nonNullCount };
  }

  function updateCharts(filteredRecords) {
    const { minMs, maxMs } = computeAxisBounds(filteredRecords);
    const { yMin, yMax } = getCustomYBounds();
    activeMinMs = minMs ?? null;
    activeMaxMs = maxMs ?? null;
    activeReboots = detectReboots(records);

    const { datasets, yLabel } = buildChannelChartData(filteredRecords);
    const chCtx = document.getElementById("tsChart").getContext("2d");
    const chOptions = buildTimeScaleOptions(yLabel, minMs, maxMs, true, { yMin, yMax });

    if (!channelChart && typeof Chart !== "undefined") {
      channelChart = new Chart(chCtx, {
        type: "line",
        data: { datasets },
        options: chOptions,
        plugins: [rebootMarkerPlugin]
      });
    } else if (channelChart) {
      channelChart.data.datasets = datasets;
      channelChart.options = chOptions;
      channelChart.update("none");
    }

    const { datasets: latDatasets, nonNullCount } = buildLatencyChartData(filteredRecords);
    const latCtx = document.getElementById("latencyChart").getContext("2d");
    const latOptions = buildTimeScaleOptions(
      "Latency (ms)",
      minMs,
      maxMs,
      true,
      { yMin: 0, suggestedMax: nonNullCount === 0 ? 50 : undefined }
    );

    if (!latencyChart && typeof Chart !== "undefined") {
      latencyChart = new Chart(latCtx, {
        type: "line",
        data: { datasets: latDatasets },
        options: latOptions,
        plugins: [rebootMarkerPlugin]
      });
    } else if (latencyChart) {
      latencyChart.data.datasets = latDatasets;
      latencyChart.options = latOptions;
      latencyChart.update("none");
    }

    const latest = filteredRecords.length ? filteredRecords[filteredRecords.length - 1] : null;
    const h = latest?.health_info || {};
    const rbDetail = activeReboots.length
      ? ` | Reboots (${activeReboots.length}): ${activeReboots.map(r => `${new Date(r.x).toLocaleTimeString()} (${r.fromUptime} -> ${r.toUptime})`).join(", ")}`
      : " | Reboots: 0";
    const nullNote = nonNullCount === 0 ? " | All latency values in current window are null" : ` | ${nonNullCount} latency points`;
    document.getElementById("healthSummary").textContent =
      `Status: ${h.health_status || "—"} | ICMP: ${fmtNum(h.icmp_latency_ms, 1)} ms | TCP: ${fmtNum(h.tcp_latency_ms, 1)} ms | HTTP: ${fmtNum(h.http_latency_ms, 1)} ms${rbDetail}${nullNote}`;
  }

  function renderLatestSummary(record, filteredCount) {
    const sys = getSystemInfo(record);
    const md = record.modem_data || {};
    const h = record.health_info || {};
    const ds = md.downstream || [];
    const us = md.upstream || [];

    document.getElementById("title").textContent =
      `${record.manufacturer || ""} ${record.model || "Modem"} — Live Telemetry`;
    document.getElementById("subtitle").innerHTML =
      `Sample: ${record.recorded_at || ""} | Modem Clock: ${sys.current_time || "—"} | <span id="sampleCount">${filteredCount}</span> matching samples`;

    const badge = document.getElementById("statusBadge");
    const online = record.connection_status === "online" && record.docsis_status === "Operational";
    badge.textContent = `${record.connection_status || "unknown"} / ${record.docsis_status || "unknown"}`;
    badge.className = "badge " + (online ? "" : "bad");

    const snrSt = stats(ds.map(c => c.snr).filter(v => typeof v === "number"));
    const dsPwrSt = stats(ds.map(c => c.power).filter(v => typeof v === "number"));
    const usPwrSt = stats(us.map(c => c.power).filter(v => typeof v === "number"));

    document.getElementById("kpis").innerHTML = `
      <div class="card" style="margin-bottom:0;">
        <div class="label">Uptime</div>
        <div class="value">${sys.system_uptime || "—"}</div>
        <div class="sub">Health: ${h.health_status || "—"}</div>
      </div>
      <div class="card" style="margin-bottom:0;">
        <div class="label">ICMP / TCP Latency</div>
        <div class="value">${fmtNum(h.icmp_latency_ms, 1)} / ${fmtNum(h.tcp_latency_ms, 1)} ms</div>
        <div class="sub">HTTP: ${fmtNum(h.http_latency_ms, 1)} ms</div>
      </div>
      <div class="card" style="margin-bottom:0;">
        <div class="label">Downstream SNR</div>
        <div class="value ${snrSt ? snrClass(snrSt.min) : ""}">${snrSt ? fmtNum(snrSt.avg, 1) + " dB avg" : "—"}</div>
        <div class="sub">${snrSt ? `Min ${fmtNum(snrSt.min)} / Max ${fmtNum(snrSt.max)}` : ""}</div>
      </div>
      <div class="card" style="margin-bottom:0;">
        <div class="label">Downstream Power</div>
        <div class="value">${dsPwrSt ? fmtNum(dsPwrSt.avg, 1) + " dBmV" : "—"}</div>
        <div class="sub">${dsPwrSt ? `Min ${fmtNum(dsPwrSt.min)} / Max ${fmtNum(dsPwrSt.max)}` : ""}</div>
      </div>
      <div class="card" style="margin-bottom:0;">
        <div class="label">Codeword Errors</div>
        <div class="value ${(sys.total_uncorrected || 0) > 0 ? "bad" : "ok"}">${sys.total_corrected ?? 0} / ${sys.total_uncorrected ?? 0}</div>
        <div class="sub">US Pwr: ${usPwrSt ? `${fmtNum(usPwrSt.min)}–${fmtNum(usPwrSt.max)} dBmV` : "—"}</div>
      </div>
    `;

    document.getElementById("dsCount").textContent = ds.length;
    document.getElementById("dsBody").innerHTML = ds.map(c => `
      <tr>
        <td>${c.channel_number ?? "—"}</td>
        <td>${(c.channel_type || "").toUpperCase()}</td>
        <td>${c.channel_id ?? "—"}</td>
        <td>${typeof c.frequency === "number" ? (c.frequency / 1e6).toFixed(1) : "—"}</td>
        <td class="${dsPowerClass(c.power)}">${fmtNum(c.power, 2)}</td>
        <td class="${snrClass(c.snr)}">${fmtNum(c.snr, 1)}</td>
        <td>${c.corrected ?? "—"}</td>
        <td class="${(c.uncorrected || 0) > 0 ? "bad" : ""}">${c.uncorrected ?? "—"}</td>
      </tr>
    `).join("");

    document.getElementById("usCount").textContent = us.length;
    document.getElementById("usBody").innerHTML = us.map(c => `
      <tr>
        <td>${c.channel_number ?? "—"}</td>
        <td>${(c.channel_type || "").toUpperCase()}</td>
        <td>${c.channel_id ?? "—"}</td>
        <td>${typeof c.frequency === "number" ? (c.frequency / 1e6).toFixed(1) : "—"}</td>
        <td>${fmtNum(c.power, 1)}</td>
        <td>${c.symbol_rate ?? "—"}</td>
      </tr>
    `).join("");
  }

  function refreshView() {
    renderTimer = null;
    const filtered = getFilteredRecords();
    updateRangeUI(filtered);
    syncChannelDropdown(filtered.length ? filtered : records);
    updateCharts(filtered);
    const latest = filtered.length ? filtered[filtered.length - 1] : (records.length ? records[records.length - 1] : null);
    if (latest) {
      renderLatestSummary(latest, filtered.length);
    } else {
      document.getElementById("sampleCount").textContent = "0";
    }
  }

  function scheduleRefresh() {
    if (renderTimer !== null) return;
    renderTimer = setTimeout(refreshView, 40);
  }

  function appendParsedRecord(record) {
    record._ms = Date.parse(record.recorded_at || "");
    const sys = getSystemInfo(record);
    record._uptimeStr = sys.system_uptime || null;
    record._uptimeSec = parseUptimeSeconds(record._uptimeStr);
    records.push(record);
    if (records.length > MAX_SAMPLES) {
      records.shift();
    }
  }

  document.getElementById("metricSelect").addEventListener("change", refreshView);
  document.getElementById("channelSelect").addEventListener("change", () => {
    updateCharts(getFilteredRecords());
  });
  document.getElementById("yMinInput").addEventListener("input", () => {
    updateCharts(getFilteredRecords());
  });
  document.getElementById("yMaxInput").addEventListener("input", () => {
    updateCharts(getFilteredRecords());
  });
  document.getElementById("clearYBtn").addEventListener("click", () => {
    document.getElementById("yMinInput").value = "";
    document.getElementById("yMaxInput").value = "";
    updateCharts(getFilteredRecords());
  });
  document.getElementById("showRebootsCb").addEventListener("change", () => {
    updateCharts(getFilteredRecords());
  });

  document.getElementById("rangeModeSelect").addEventListener("change", () => {
    const mode = document.getElementById("rangeModeSelect").value;
    const fromInput = document.getElementById("fromInput");
    const toInput = document.getElementById("toInput");
    const now = Date.now();
    if (mode !== "all" && !fromInput.value) {
      fromInput.value = toLocalInputValue(now - HOUR_MS);
    }
    if (mode === "between" && !toInput.value) {
      toInput.value = toLocalInputValue(now);
    }
    refreshView();
  });

  document.getElementById("fromInput").addEventListener("change", refreshView);
  document.getElementById("toInput").addEventListener("change", refreshView);

  document.getElementById("resetRangeBtn").addEventListener("click", () => {
    document.getElementById("rangeModeSelect").value = "all";
    document.getElementById("fromInput").value = "";
    document.getElementById("toInput").value = "";
    refreshView();
  });

  document.getElementById("toggleAllBtn").addEventListener("click", () => {
    if (!channelChart) return;
    allVisible = !allVisible;
    channelChart.data.datasets.forEach((ds, i) => {
      channelChart.setDatasetVisibility(i, allVisible);
    });
    channelChart.update();
  });

  document.getElementById("clearHistoryBtn").addEventListener("click", () => {
    records.splice(0, records.length);
    refreshView();
  });

  const evtSource = new EventSource("/events");
  evtSource.addEventListener("init", (event) => {
    try {
      const batch = JSON.parse(event.data);
      records.splice(0, records.length);
      for (const item of batch) {
        appendParsedRecord(item);
      }
      refreshView();
    } catch (e) {
      console.error("Failed to parse init batch", e);
    }
  });
  evtSource.onmessage = (event) => {
    try {
      appendParsedRecord(JSON.parse(event.data));
      scheduleRefresh();
    } catch (e) {
      console.error("Failed to parse SSE payload", e);
    }
  };
  evtSource.onerror = () => {
    const badge = document.getElementById("statusBadge");
    badge.textContent = "Reconnecting...";
    badge.className = "badge warn";
  };
</script>
</body>
</html>
"""


class LogTailer:
    def __init__(self, filepath: str, history_limit: int = 300):
        self.filepath = filepath
        self.history_limit = history_limit
        self.lock = threading.Lock()
        self.recent_lines: list[str] = []
        self.clients: list[dict] = []
        self._stop = threading.Event()

    def _read_initial(self):
        if not os.path.exists(self.filepath):
            return 0
        with open(self.filepath, "rb") as f:
            raw = f.read()
            offset = len(raw)

        lines = [ln.decode("utf-8", errors="replace").strip() for ln in raw.splitlines() if ln.strip()]
        valid = []
        for ln in lines[-self.history_limit :]:
            try:
                json.loads(ln)
                valid.append(ln)
            except json.JSONDecodeError:
                continue
        self.recent_lines = valid
        return offset

    def _broadcast(self, raw_json: str):
        with self.lock:
            self.recent_lines.append(raw_json)
            if len(self.recent_lines) > self.history_limit:
                self.recent_lines.pop(0)
            for client in self.clients:
                client["live"].append(raw_json)

    def register_client(self) -> dict:
        with self.lock:
            client = {
                "init": list(self.recent_lines),
                "live": [],
            }
            self.clients.append(client)
            return client

    def unregister_client(self, client: dict):
        with self.lock:
            if client in self.clients:
                self.clients.remove(client)

    def watch(self):
        offset = self._read_initial()
        while not self._stop.is_set():
            try:
                if not os.path.exists(self.filepath):
                    time.sleep(0.5)
                    continue

                size = os.path.getsize(self.filepath)
                if size < offset:
                    offset = 0

                if size > offset:
                    with open(self.filepath, "rb") as f:
                        f.seek(offset)
                        chunk = f.read(size - offset)

                    last_nl = chunk.rfind(b"\n")
                    if last_nl == -1:
                        time.sleep(0.5)
                        continue

                    complete_bytes = chunk[: last_nl + 1]
                    offset += len(complete_bytes)

                    for raw_line in complete_bytes.splitlines():
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if not line:
                            continue
                        try:
                            json.loads(line)
                            self._broadcast(line)
                        except json.JSONDecodeError:
                            continue
            except OSError:
                pass
            time.sleep(0.5)

    def stop(self):
        self._stop.set()


def make_handler(tailer: LogTailer):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                body = HTML_PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()

                client = tailer.register_client()
                try:
                    init_items = client["init"]
                    client["init"] = []
                    init_payload = f"event: init\ndata: [{','.join(init_items)}]\n\n".encode("utf-8")
                    self.wfile.write(init_payload)
                    self.wfile.flush()

                    while True:
                        pushed = False
                        while client["live"]:
                            msg = client["live"].pop(0)
                            payload = f"data: {msg}\n\n".encode("utf-8")
                            self.wfile.write(payload)
                            pushed = True
                        if pushed:
                            self.wfile.flush()
                        else:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                            time.sleep(0.5)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    tailer.unregister_client(client)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format, *args):
            return

    return Handler


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def main():
    parser = argparse.ArgumentParser(description="Live web dashboard with time-series charts for DOCSIS JSONL logs.")
    parser.add_argument("logfile", help="Path to the .jsonl file being appended to")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Port number (default: 8080)")
    parser.add_argument("--history", type=int, default=300, help="Initial samples to load (default: 300)")
    args = parser.parse_args()

    tailer = LogTailer(args.logfile, history_limit=args.history)
    watcher_thread = threading.Thread(target=tailer.watch, daemon=True)
    watcher_thread.start()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(tailer))
    print(f"Tailing '{args.logfile}' -> http://{args.host}:{args.port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        tailer.stop()
        server.shutdown()


if __name__ == "__main__":
    main()
