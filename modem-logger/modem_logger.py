#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "solentlabs-cable-modem-monitor-catalog",
#     "solentlabs-cable-modem-monitor-core[cbn,sjcl]",
# ]
# ///

"""Standalone cable modem monitor and logger using Solent Labs Core + Catalog.

Polls a supported cable modem (defaulting to Netgear models) without Home
Assistant and records the same snapshot data (channels, signal power/SNR,
corrected/uncorrected errors, system info, and health probe latencies) as
JSON Lines.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from solentlabs.cable_modem_monitor_catalog import CATALOG_PATH
from solentlabs.cable_modem_monitor_core.catalog_manager import (
    ModemSummary,
    list_modems,
)
from solentlabs.cable_modem_monitor_core.config_loader import (
    load_modem_config,
    load_parser_config,
)
from solentlabs.cable_modem_monitor_core.connectivity import (
    detect_protocol,
    test_http_head,
    test_icmp,
)
from solentlabs.cable_modem_monitor_core.orchestration import (
    HealthMonitor,
    ModemSnapshot,
    Orchestrator,
    create_orchestrator,
)
from solentlabs.cable_modem_monitor_core.orchestration.models import ModemIdentity
from solentlabs.cable_modem_monitor_core.post_processor import load_post_processor

LOGGER = logging.getLogger("modem_logger")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Log DOCSIS signal, error counters, and health probes from a cable modem without Home Assistant."
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List supported modems in the catalog (filtered by --manufacturer if given) and exit.",
    )
    parser.add_argument(
        "--manufacturer",
        default="netgear",
        help="Modem manufacturer directory/name in the catalog (default: netgear; use 'all' with --list).",
    )
    parser.add_argument(
        "-m",
        "--model",
        help="Modem model name (e.g., cm1200, cm2000, cm3000).",
    )
    parser.add_argument(
        "--variant",
        default=None,
        help="Optional modem config variant (loads modem-<variant>.yaml, e.g., 'basic' for cm1200).",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Modem IP/hostname or URL (defaults to modem.yaml default_host, usually 192.168.100.1).",
    )
    parser.add_argument(
        "-u",
        "--username",
        default=os.environ.get("MODEM_USERNAME", ""),
        help="Modem login username (or set MODEM_USERNAME env var).",
    )
    parser.add_argument(
        "-p",
        "--password",
        default=os.environ.get("MODEM_PASSWORD", ""),
        help="Modem login password (or set MODEM_PASSWORD env var).",
    )
    parser.add_argument(
        "-i",
        "--interval",
        type=float,
        default=60.0,
        help="Polling interval in seconds (default: 60).",
    )
    parser.add_argument(
        "-n",
        "--count",
        type=int,
        default=0,
        help="Number of polls to run before exiting; 0 runs continuously (default: 0).",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("modem_log.jsonl"),
        help="Output JSON Lines file path (default: modem_log.jsonl).",
    )
    parser.add_argument(
        "--no-health",
        action="store_true",
        help="Disable ICMP/TCP/HTTP health probes.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser.parse_args(argv)


def print_catalog(manufacturer: str) -> None:
    """Print supported modems from the installed catalog."""
    modems = list_modems(CATALOG_PATH)
    target = manufacturer.strip().lower()
    if target and target != "all":
        modems = [m for m in modems if m.manufacturer.lower() == target]

    modems.sort(key=lambda m: (m.manufacturer.lower(), m.model.lower()))
    if not modems:
        print(f"No modems found for manufacturer={manufacturer!r}. Try --manufacturer all --list.")
        return

    for summary in modems:
        variants = [p.stem.removeprefix("modem-") for p in sorted(summary.path.glob("modem-*.yaml"))]
        variant_note = f" variants={','.join(variants)}" if variants else ""
        docsis = f"DOCSIS {summary.docsis_version}" if summary.docsis_version else "DOCSIS ?"
        print(
            f"{summary.manufacturer:<12} {summary.model:<14} "
            f"auth={summary.auth_strategy:<8} {docsis:<11} "
            f"host={summary.default_host}{variant_note}"
        )


def resolve_modem_summary(manufacturer: str, model: str) -> ModemSummary:
    """Locate a modem directory in the catalog by manufacturer and model."""
    mfr_target = manufacturer.strip().lower()
    model_target = model.strip().lower()
    for summary in list_modems(CATALOG_PATH):
        if summary.manufacturer.lower() == mfr_target and (
            summary.model.lower() == model_target or summary.path.name.lower() == model_target
        ):
            return summary
    raise ValueError(
        f"Modem {manufacturer!r} / {model!r} not found in catalog. "
        f"Run with --list --manufacturer {manufacturer} to see options."
    )


def build_runtime(
    summary: ModemSummary,
    *,
    variant: str | None,
    host_override: str | None,
    username: str,
    password: str,
    enable_health: bool,
) -> tuple[Orchestrator, HealthMonitor | None, ModemIdentity, str]:
    """Load modem configs, probe protocol, and create Core orchestrator."""
    modem_dir = summary.path
    modem_yaml = modem_dir / f"modem-{variant}.yaml" if variant else modem_dir / "modem.yaml"
    if not modem_yaml.exists():
        raise FileNotFoundError(f"Modem config file not found: {modem_yaml}")

    parser_yaml = modem_dir / "parser.yaml"
    parser_py = modem_dir / "parser.py"

    modem_config = load_modem_config(modem_yaml)
    parser_config = load_parser_config(parser_yaml) if parser_yaml.exists() else None
    post_processor = load_post_processor(parser_py) if parser_py.exists() else None

    target_host = host_override or modem_config.default_host
    conn = detect_protocol(target_host)
    if not conn.success or not conn.working_url:
        raise ConnectionError(conn.error or f"Unable to connect to {target_host}")

    base_url = conn.working_url
    health_cfg = modem_config.health
    http_probe = enable_health and (health_cfg.http_probe if health_cfg else True)

    supports_icmp = False
    supports_head = False
    if enable_health:
        bare_host = target_host.split("://")[-1].split("/")[0].split(":")[0]
        want_icmp = health_cfg.supports_icmp if health_cfg else True
        want_head = health_cfg.supports_head if health_cfg else True
        supports_icmp = test_icmp(bare_host) if want_icmp else False
        supports_head = test_http_head(base_url, legacy_ssl=conn.legacy_ssl) if want_head else False

    orchestrator, health_monitor, identity = create_orchestrator(
        modem_config=modem_config,
        parser_config=parser_config,
        post_processor=post_processor,
        base_url=base_url,
        username=username,
        password=password,
        legacy_ssl=conn.legacy_ssl,
        supports_icmp=supports_icmp,
        supports_head=supports_head,
        http_probe=http_probe,
        model=modem_config.model,
    )
    return orchestrator, health_monitor, identity, base_url


def build_record(snapshot: ModemSnapshot, identity: ModemIdentity) -> dict[str, Any]:
    """Convert a ModemSnapshot into a JSON-serializable log record."""
    payload = snapshot.to_event_payload().model_dump(mode="json")
    return {
        "recorded_at": datetime.now(UTC).isoformat(),
        "manufacturer": identity.manufacturer,
        "model": identity.model,
        **payload,
    }


def format_summary(record: dict[str, Any]) -> str:
    """Format a concise one-line status summary for console output."""
    modem_data = record.get("modem_data") or {}
    ds = modem_data.get("downstream") or []
    us = modem_data.get("upstream") or []
    sys_info = modem_data.get("system_info") or {}
    corr = sys_info.get("total_corrected")
    uncorr = sys_info.get("total_uncorrected")
    health = record.get("health_info") or {}
    icmp_ms = health.get("icmp_latency_ms")
    tcp_ms = health.get("tcp_latency_ms")

    parts = [
        record["recorded_at"],
        f"{record['manufacturer']} {record['model']}",
        f"conn={record['connection_status']}",
        f"docsis={record['docsis_status']}",
        f"ds={len(ds)}",
        f"us={len(us)}",
    ]
    if corr is not None or uncorr is not None:
        parts.append(f"corr={corr} uncorr={uncorr}")
    if icmp_ms is not None:
        parts.append(f"icmp={icmp_ms:.1f}ms")
    if tcp_ms is not None:
        parts.append(f"tcp={tcp_ms:.1f}ms")
    if record.get("error"):
        parts.append(f"err={record['error']!r}")
    return " | ".join(parts)


def run_poll_loop(
    orchestrator: Orchestrator,
    health_monitor: HealthMonitor | None,
    identity: ModemIdentity,
    *,
    interval: float,
    count: int,
    output_path: Path,
) -> int:
    """Execute polling loop and append records as JSON Lines."""
    stopping = False

    def _handle_stop(_signum: int, _frame: Any) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    polls = 0

    try:
        with output_path.open("a", encoding="utf-8") as fh:
            while not stopping:
                started = time.monotonic()
                if health_monitor is not None:
                    health_monitor.ping()

                snapshot = orchestrator.get_modem_data()
                record = build_record(snapshot, identity)
                fh.write(json.dumps(record) + "\n")
                fh.flush()

                print(format_summary(record), flush=True)
                polls += 1
                if count > 0 and polls >= count:
                    break

                elapsed = time.monotonic() - started
                sleep_for = max(0.0, interval - elapsed)
                # Sleep in short increments so Ctrl-C exits promptly.
                deadline = time.monotonic() + sleep_for
                while not stopping and time.monotonic() < deadline:
                    time.sleep(min(0.5, deadline - time.monotonic()))
    finally:
        orchestrator.close()

    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if args.list:
        print_catalog(args.manufacturer)
        return 0

    if not args.model:
        print("Error: --model is required (or pass --list to see supported models).", file=sys.stderr)
        return 2

    try:
        summary = resolve_modem_summary(args.manufacturer, args.model)
        orchestrator, health_monitor, identity, base_url = build_runtime(
            summary,
            variant=args.variant,
            host_override=args.host,
            username=args.username,
            password=args.password,
            enable_health=not args.no_health,
        )
    except Exception as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 1

    print(
        f"Monitoring {identity.manufacturer} {identity.model} at {base_url} -> {args.output}",
        flush=True,
    )
    return run_poll_loop(
        orchestrator,
        health_monitor,
        identity,
        interval=args.interval,
        count=args.count,
        output_path=args.output,
    )


if __name__ == "__main__":
    raise SystemExit(main())
