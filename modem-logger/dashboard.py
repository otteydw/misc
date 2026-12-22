import argparse
import json
import os
import statistics
import time

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table


def tail_new_lines(filepath: str, offset: int) -> tuple[list[str], int]:
    if not os.path.exists(filepath):
        return [], 0
    size = os.path.getsize(filepath)
    if size < offset:
        offset = 0
    if size == offset:
        return [], offset
    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        f.seek(offset)
        data = f.read()
        new_offset = f.tell()
    lines = [ln.strip() for ln in data.splitlines() if ln.strip()]
    return lines, new_offset


def build_view(rec: dict) -> Layout:
    sys_info = rec.get("system_info", {})
    md = rec.get("modem_data", {})
    ds = md.get("downstream", [])
    us = md.get("upstream", [])

    ds_snrs = [c["snr"] for c in ds if isinstance(c.get("snr"), (int, float))]
    ds_pwrs = [c["power"] for c in ds if isinstance(c.get("power"), (int, float))]
    us_pwrs = [c["power"] for c in us if isinstance(c.get("power"), (int, float))]

    summary = (
        f"[bold]{rec.get('manufacturer', '')} {rec.get('model', '')}[/bold] | "
        f"Status: [green]{rec.get('connection_status')}/{rec.get('docsis_status')}[/green] | "
        f"Uptime: {sys_info.get('system_uptime', '—')} | "
        f"Sample: {rec.get('recorded_at', '—')}\n"
        f"DS SNR (min/avg/max): "
        f"{f'{min(ds_snrs):.1f}/{statistics.mean(ds_snrs):.1f}/{max(ds_snrs):.1f} dB' if ds_snrs else '—'} | "
        f"DS Pwr: "
        f"{f'{min(ds_pwrs):.1f}/{statistics.mean(ds_pwrs):.1f}/{max(ds_pwrs):.1f} dBmV' if ds_pwrs else '—'} | "
        f"US Pwr: "
        f"{f'{min(us_pwrs):.1f}/{max(us_pwrs):.1f} dBmV' if us_pwrs else '—'} | "
        f"Corr/Uncorr: {sys_info.get('total_corrected', 0)}/{sys_info.get('total_uncorrected', 0)}"
    )

    ds_table = Table(title=f"Downstream ({len(ds)} ch)", expand=True)
    for col in ["#", "Type", "Freq MHz", "Power", "SNR", "Corr", "Uncorr"]:
        ds_table.add_column(col, justify="right" if col != "Type" else "left")

    for c in ds:
        freq = f"{c['frequency'] / 1e6:.1f}" if isinstance(c.get("frequency"), (int, float)) else "—"
        pwr = f"{c['power']:.2f}" if isinstance(c.get("power"), (int, float)) else "—"
        snr = f"{c['snr']:.1f}" if isinstance(c.get("snr"), (int, float)) else "—"
        ds_table.add_row(
            str(c.get("channel_number", "—")),
            str(c.get("channel_type", "")).upper(),
            freq,
            pwr,
            snr,
            str(c.get("corrected") if c.get("corrected") is not None else "—"),
            str(c.get("uncorrected") if c.get("uncorrected") is not None else "—"),
        )

    us_table = Table(title=f"Upstream ({len(us)} ch)", expand=True)
    for col in ["#", "Type", "Freq MHz", "Power", "SymRate"]:
        us_table.add_column(col, justify="right" if col != "Type" else "left")

    for c in us:
        freq = f"{c['frequency'] / 1e6:.1f}" if isinstance(c.get("frequency"), (int, float)) else "—"
        pwr = f"{c['power']:.1f}" if isinstance(c.get("power"), (int, float)) else "—"
        us_table.add_row(
            str(c.get("channel_number", "—")),
            str(c.get("channel_type", "")).upper(),
            freq,
            pwr,
            str(c.get("symbol_rate") if c.get("symbol_rate") is not None else "—"),
        )

    layout = Layout()
    layout.split_column(
        Layout(Panel(summary, title="Modem Summary"), size=4),
        Layout(name="channels"),
    )
    layout["channels"].split_row(Layout(ds_table, ratio=2), Layout(us_table, ratio=1))
    return layout


def main():
    parser = argparse.ArgumentParser(description="Terminal live viewer for DOCSIS JSONL logs.")
    parser.add_argument("logfile", help="Path to the .jsonl file")
    args = parser.parse_args()

    console = Console()
    offset = 0
    latest_record = None

    # Load last valid record if file already has lines
    if os.path.exists(args.logfile):
        with open(args.logfile, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        latest_record = json.loads(line)
                    except json.JSONDecodeError:
                        pass
            offset = f.tell()

    with Live(console=console, refresh_per_second=2, screen=True) as live:
        while True:
            new_lines, offset = tail_new_lines(args.logfile, offset)
            for ln in new_lines:
                try:
                    latest_record = json.loads(ln)
                except json.JSONDecodeError:
                    continue

            if latest_record:
                live.update(build_view(latest_record))
            else:
                live.update(Panel(f"Waiting for valid JSONL lines in [bold]{args.logfile}[/bold]..."))
            time.sleep(0.5)


if __name__ == "__main__":
    main()
