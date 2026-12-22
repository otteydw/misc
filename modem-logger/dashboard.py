import argparse
import http.server
import json
import os
import socketserver
import threading
import time
from urllib.parse import urlparse

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Live DOCSIS Modem Monitor</title>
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
    padding: 2px 8px;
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
    padding: 12px 14px;
  }
  .card .label { font-size: 0.78rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
  .card .value { font-size: 1.2rem; font-weight: 700; margin-top: 4px; }
  .card .sub { font-size: 0.8rem; color: var(--muted); margin-top: 2px; }
  .tables {
    display: grid;
    grid-template-columns: 2fr 1fr;
    gap: 16px;
  }
  @media (max-width: 1050px) {
    .tables { grid-template-columns: 1fr; }
  }
  .table-wrap {
    max-height: 460px;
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
  .history { margin-top: 16px; }
</style>
</head>
<body>
  <header>
    <div>
      <h1 id="title">Waiting for log data...</h1>
      <div class="meta" id="subtitle">Tailing JSONL stream</div>
    </div>
    <div>
      <span class="badge" id="statusBadge">Connecting</span>
    </div>
  </header>

  <section class="grid-kpis" id="kpis"></section>

  <section class="tables">
    <div class="card">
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

    <div class="card">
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

  <section class="card history">
    <h2 style="margin:0 0 10px 0; font-size:1rem;">Recent Samples</h2>
    <div class="table-wrap" style="max-height: 200px;">
      <table>
        <thead>
          <tr>
            <th>Recorded At</th>
            <th>Status</th>
            <th>Uptime</th>
            <th>DS SNR (Min/Avg/Max)</th>
            <th>DS Power (Min/Avg/Max)</th>
            <th>US Power (Min/Max)</th>
            <th>Total Corr / Uncorr</th>
          </tr>
        </thead>
        <tbody id="histBody"></tbody>
      </table>
    </div>
  </section>

<script>
  const historyRows = [];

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

  function render(record) {
    const sys = record.system_info || {};
    const md = record.modem_data || {};
    const ds = md.downstream || [];
    const us = md.upstream || [];

    document.getElementById("title").textContent =
      `${record.manufacturer || ""} ${record.model || "Modem"} — Live Telemetry`;
    document.getElementById("subtitle").textContent =
      `Sample: ${record.recorded_at || ""} | Modem Clock: ${sys.current_time || "—"}`;

    const badge = document.getElementById("statusBadge");
    const online = record.connection_status === "online" && record.docsis_status === "Operational";
    badge.textContent = `${record.connection_status || "unknown"} / ${record.docsis_status || "unknown"}`;
    badge.className = "badge " + (online ? "" : "bad");

    const dsSnrs = ds.map(c => c.snr).filter(v => typeof v === "number");
    const dsPwrs = ds.map(c => c.power).filter(v => typeof v === "number");
    const usPwrs = us.map(c => c.power).filter(v => typeof v === "number");

    const snrSt = stats(dsSnrs);
    const dsPwrSt = stats(dsPwrs);
    const usPwrSt = stats(usPwrs);

    document.getElementById("kpis").innerHTML = `
      <div class="card">
        <div class="label">Uptime</div>
        <div class="value">${sys.system_uptime || "—"}</div>
        <div class="sub">Schema v${record.schema_version ?? "?"}</div>
      </div>
      <div class="card">
        <div class="label">Downstream SNR</div>
        <div class="value ${snrSt ? snrClass(snrSt.min) : ""}">${snrSt ? fmtNum(snrSt.avg, 1) + " dB avg" : "—"}</div>
        <div class="sub">${snrSt ? `Min ${fmtNum(snrSt.min)} / Max ${fmtNum(snrSt.max)}` : ""}</div>
      </div>
      <div class="card">
        <div class="label">Downstream Power</div>
        <div class="value">${dsPwrSt ? fmtNum(dsPwrSt.avg, 1) + " dBmV" : "—"}</div>
        <div class="sub">${dsPwrSt ? `Min ${fmtNum(dsPwrSt.min)} / Max ${fmtNum(dsPwrSt.max)}` : ""}</div>
      </div>
      <div class="card">
        <div class="label">Upstream Power</div>
        <div class="value">${usPwrSt ? fmtNum(usPwrSt.avg, 1) + " dBmV" : "—"}</div>
        <div class="sub">${usPwrSt ? `Min ${fmtNum(usPwrSt.min)} / Max ${fmtNum(usPwrSt.max)}` : ""}</div>
      </div>
      <div class="card">
        <div class="label">Codeword Errors</div>
        <div class="value ${(sys.total_uncorrected || 0) > 0 ? "bad" : "ok"}">${sys.total_corrected ?? 0} / ${sys.total_uncorrected ?? 0}</div>
        <div class="sub">Rate: ${sys.rate_corrected ?? 0} / ${sys.rate_uncorrected ?? 0}</div>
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

    historyRows.unshift({
      recorded_at: record.recorded_at,
      status: `${record.connection_status}/${record.docsis_status}`,
      uptime: sys.system_uptime || "—",
      snrSummary: snrSt ? `${fmtNum(snrSt.min)} / ${fmtNum(snrSt.avg)} / ${fmtNum(snrSt.max)}` : "—",
      dsPwrSummary: dsPwrSt ? `${fmtNum(dsPwrSt.min)} / ${fmtNum(dsPwrSt.avg)} / ${fmtNum(dsPwrSt.max)}` : "—",
      usPwrSummary: usPwrSt ? `${fmtNum(usPwrSt.min)} / ${fmtNum(usPwrSt.max)}` : "—",
      errs: `${sys.total_corrected ?? 0} / ${sys.total_uncorrected ?? 0}`
    });
    if (historyRows.length > 50) historyRows.pop();

    document.getElementById("histBody").innerHTML = historyRows.map(r => `
      <tr>
        <td>${r.recorded_at}</td>
        <td>${r.status}</td>
        <td>${r.uptime}</td>
        <td>${r.snrSummary}</td>
        <td>${r.dsPwrSummary}</td>
        <td>${r.usPwrSummary}</td>
        <td>${r.errs}</td>
      </tr>
    `).join("");
  }

  const evtSource = new EventSource("/events");
  evtSource.onmessage = (event) => {
    try {
      render(JSON.parse(event.data));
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
    def __init__(self, filepath: str, history_limit: int = 20):
        self.filepath = filepath
        self.history_limit = history_limit
        self.lock = threading.Lock()
        self.recent_lines: list[str] = []
        self.clients: list[list[str]] = []
        self._stop = threading.Event()

    def _read_initial(self):
        if not os.path.exists(self.filepath):
            return 0
        with open(self.filepath, "r", encoding="utf-8", errors="replace") as f:
            lines = [line.strip() for line in f if line.strip()]
            self.recent_lines = lines[-self.history_limit :]
            return f.tell()

    def _broadcast(self, raw_json: str):
        with self.lock:
            self.recent_lines.append(raw_json)
            if len(self.recent_lines) > self.history_limit:
                self.recent_lines.pop(0)
            for queue in self.clients:
                queue.append(raw_json)

    def register_client(self) -> list[str]:
        with self.lock:
            q = list(self.recent_lines)
            self.clients.append(q)
            return q

    def unregister_client(self, q: list[str]):
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def watch(self):
        offset = self._read_initial()
        while not self._stop.is_set():
            try:
                if not os.path.exists(self.filepath):
                    time.sleep(0.5)
                    continue

                size = os.path.getsize(self.filepath)
                # Handle log rotation or truncation
                if size < offset:
                    offset = 0

                if size > offset:
                    with open(self.filepath, "r", encoding="utf-8", errors="replace") as f:
                        f.seek(offset)
                        chunk = f.read()
                        offset = f.tell()

                    for line in chunk.splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            json.loads(line)  # validate JSON line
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

                queue = tailer.register_client()
                try:
                    while True:
                        pushed = False
                        while queue:
                            msg = queue.pop(0)
                            payload = f"data: {msg}\n\n".encode("utf-8")
                            self.wfile.write(payload)
                            pushed = True
                        if pushed:
                            self.wfile.flush()
                        else:
                            # Send comment heartbeat every ~5s to detect disconnects
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                            time.sleep(0.5)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    tailer.unregister_client(queue)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format, *args):
            # Quiet standard HTTP request logs
            return

    return Handler


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def main():
    parser = argparse.ArgumentParser(description="Live web viewer for DOCSIS JSONL logs.")
    parser.add_argument("logfile", help="Path to the .jsonl file being appended to")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Port number (default: 8080)")
    args = parser.parse_args()

    tailer = LogTailer(args.logfile)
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
