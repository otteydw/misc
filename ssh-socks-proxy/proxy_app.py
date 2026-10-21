#!/usr/bin/env python3
"""SSH SOCKS Proxy — macOS menu bar app for an SSH SOCKS5 tunnel.

Usage:
    python proxy_app.py

Requires:
    pip install rumps pyyaml
"""

import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import rumps
import yaml  # type: ignore[import-untyped]

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_PATH = Path(__file__).parent / "proxy_app.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
CONFIG_ENV_VAR = "SSH_SOCKS_PROXY_CONFIG"
USER_CONFIG_PATH = Path.home() / ".config" / "ssh-socks-proxy" / "config.yaml"

ICON_UP = "🟢"  # Menu bar title when proxy is connected
ICON_DOWN = "🔴"  # Menu bar title when proxy is disconnected
ICON_BUSY = "🟡"  # Transitioning state


# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------
def config_paths() -> list[Path]:
    """Return the explicit config path and the user config path."""
    paths = []
    configured_path = os.environ.get(CONFIG_ENV_VAR)
    if configured_path:
        paths.append(Path(configured_path).expanduser())
    paths.append(USER_CONFIG_PATH)
    return paths


def load_config() -> dict:
    """Load the first available config and apply non-sensitive defaults."""
    defaults: dict[str, dict[str, object]] = {
        "ssh": {"socks_port": 1080, "extra_args": []},
        "app": {"check_interval": 30, "reconnect_on_drop": True},
    }
    config_path = next((path for path in config_paths() if path.is_file()), None)
    if config_path is None:
        raise ValueError(f"No configuration found. Copy config.example.yaml to {USER_CONFIG_PATH} and set ssh.host.")

    with config_path.open() as config_file:
        cfg: dict = yaml.safe_load(config_file) or {}

    for section, values in defaults.items():
        cfg.setdefault(section, {})
        for key, val in values.items():
            cfg[section].setdefault(key, val)

    host = cfg.get("ssh", {}).get("host")
    if not isinstance(host, str) or not host.strip():
        raise ValueError(f"Missing required ssh.host in {config_path}")

    log.info("Loaded configuration from %s.", config_path)
    return cfg


# ---------------------------------------------------------------------------
# Tunnel manager
# ---------------------------------------------------------------------------
class TunnelManager:
    """Manage the lifecycle of an SSH SOCKS5 tunnel process."""

    def __init__(self, cfg: dict):
        """Initialize a tunnel manager from the loaded configuration."""
        self.host: str = cfg["ssh"]["host"]
        self.port: int = cfg["ssh"]["socks_port"]
        self.extra_args: list = cfg["ssh"].get("extra_args", [])
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    @property
    def is_running(self) -> bool:
        """True if the SSH subprocess is alive."""
        with self._lock:
            return self._process is not None and self._process.poll() is None

    def start(self) -> bool:
        """Launch the SSH tunnel. Returns True on success, False otherwise.

        Idempotent — safe to call even if already running.
        """
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                log.info("Tunnel already running (pid=%d).", self._process.pid)
                return True

            cmd = [
                "ssh",
                "-N",  # No remote command
                "-D",
                str(self.port),  # SOCKS5 dynamic forwarding
                "-o",
                "ExitOnForwardFailure=yes",  # Die if port forward fails
                "-o",
                "ServerAliveInterval=15",  # Keepalive every 15s
                "-o",
                "ServerAliveCountMax=3",  # 3 missed = disconnect
                *self.extra_args,
                self.host,
            ]

            log.info("Starting tunnel: %s", " ".join(cmd))
            try:
                self._process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    start_new_session=True,  # Detach from terminal signals
                )
                # Brief pause to detect immediate failures (e.g. bad host)
                time.sleep(1.5)
                if self._process.poll() is not None:
                    stderr = (self._process.stderr.read() if self._process.stderr else b"").decode(errors="replace")
                    log.error("SSH exited immediately. stderr: %s", stderr)
                    self._process = None
                    return False

                log.info("Tunnel up (pid=%d) on SOCKS port %d.", self._process.pid, self.port)
                return True
            except FileNotFoundError:
                log.error("ssh not found in PATH.")
                return False
            except Exception as exc:  # noqa: BLE001
                log.error("Failed to start tunnel: %s", exc)
                return False

    def stop(self) -> None:
        """Terminate the SSH tunnel gracefully, then forcefully if needed."""
        with self._lock:
            if self._process is None:
                return
            pid = self._process.pid
            log.info("Stopping tunnel (pid=%d).", pid)
            try:
                os.killpg(os.getpgid(pid), signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                log.warning("Tunnel did not stop cleanly; sending SIGKILL.")
                try:
                    os.killpg(os.getpgid(pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
            self._process = None
            log.info("Tunnel stopped.")

    def check_port(self) -> bool:
        """Quickly check whether the SOCKS listener accepts TCP connections."""
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=2):
                return True
        except (ConnectionRefusedError, OSError):
            return False


# ---------------------------------------------------------------------------
# Menu bar app
# ---------------------------------------------------------------------------
class SshSocksProxyApp(rumps.App):
    """macOS status-bar app for an SSH SOCKS proxy."""

    def __init__(self):
        """Initialize the menu bar app and start its health monitor."""
        cfg = load_config()
        self.tunnel = TunnelManager(cfg)
        self.check_interval: int = cfg["app"]["check_interval"]
        self.reconnect: bool = cfg["app"]["reconnect_on_drop"]

        socks_port = cfg["ssh"]["socks_port"]
        host = cfg["ssh"]["host"]

        super().__init__(
            name="SshSocksProxy",
            title=ICON_DOWN,
            menu=[
                rumps.MenuItem("Connect", callback=self.toggle_connect),
                None,  # separator
                rumps.MenuItem(f"Host: {host}", callback=None),
                rumps.MenuItem(f"SOCKS Port: {socks_port}", callback=None),
                None,
                rumps.MenuItem("View Log", callback=self.open_log),
                None,
                rumps.MenuItem("Quit", callback=self.quit),
            ],
            quit_button=None,
        )

        self.menu["Host: " + host].set_callback(None)
        self.menu["SOCKS Port: " + str(socks_port)].set_callback(None)
        log.info("SSH SOCKS proxy tunnel is disconnected; waiting for user to connect.")

        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()

    # ------------------------------------------------------------------
    # Menu callbacks
    # ------------------------------------------------------------------

    def toggle_connect(self, sender: rumps.MenuItem) -> None:
        """Connect or disconnect based on current state."""
        if self.tunnel.is_running:
            self._do_disconnect()
        else:
            self._do_connect()

    def open_log(self, _sender) -> None:
        """Open the log file in the default text editor."""
        subprocess.Popen(["open", "-t", str(LOG_PATH)])

    def quit(self, _sender) -> None:
        """Stop the tunnel before exiting the menu bar application."""
        log.info("Quit requested by user.")
        self.tunnel.stop()
        log.info("SSH SOCKS proxy application stopped.")
        rumps.quit_application()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _do_connect(self) -> None:
        self.title = ICON_BUSY
        self.menu["Connect"].title = "Connecting…"
        success = self.tunnel.start()
        if success:
            self._set_connected()
        else:
            self._set_disconnected()
            rumps.notification(
                title="SSH SOCKS Proxy",
                subtitle="Connection Failed",
                message=f"Could not connect to {self.tunnel.host}. Check the log for details.",
            )

    def _do_disconnect(self) -> None:
        self.title = ICON_BUSY
        self.tunnel.stop()
        self._set_disconnected()

    def _set_connected(self) -> None:
        self.title = ICON_UP
        self.menu["Connect"].title = "Disconnect"

    def _set_disconnected(self) -> None:
        self.title = ICON_DOWN
        self.menu["Connect"].title = "Connect"

    # ------------------------------------------------------------------
    # Background monitor
    # ------------------------------------------------------------------

    def _monitor_loop(self) -> None:
        """Periodically verify the tunnel is alive; auto-reconnect if needed."""
        while True:
            time.sleep(self.check_interval)
            try:
                self._health_check()
            except Exception as exc:  # noqa: BLE001
                log.error("Monitor loop error: %s", exc)

    def _health_check(self) -> None:
        if not self.tunnel.is_running:
            if self.title == ICON_UP:
                log.warning("Tunnel process died unexpectedly.")
                self._set_disconnected()
                if self.reconnect:
                    log.info("Auto-reconnecting…")
                    self._do_connect()
            return

        if not self.tunnel.check_port():
            log.warning("SOCKS port not responding despite process being alive.")
        else:
            log.debug("Health check OK.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main() -> None:
    """Start the SSH SOCKS proxy menu bar application."""
    log.info("SSH SOCKS proxy application starting.")
    app = SshSocksProxyApp()
    app.run()


if __name__ == "__main__":
    main()
