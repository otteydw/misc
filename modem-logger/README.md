# Modem Logger

Standalone cable modem monitor and logger powered by
[`solentlabs-cable-modem-monitor-core`](https://pypi.org/project/solentlabs-cable-modem-monitor-core/)
and
[`solentlabs-cable-modem-monitor-catalog`](https://pypi.org/project/solentlabs-cable-modem-monitor-catalog/),
with no Home Assistant installation required.

Uses PEP 723 inline script metadata so [`uv`](https://docs.astral.sh/uv/) resolves
dependencies automatically.

## Wrapper script

[`run_modem_logger.sh`](run_modem_logger.sh) is preconfigured for a Netgear
CM2050V: it unsets `REQUESTS_CA_BUNDLE` and `CURL_CA_BUNDLE`, defaults
`MODEM_USERNAME=admin` (overridable via environment variable), reads
`MODEM_PASSWORD` from your macOS login Keychain if not already set in the
environment, passes `--model CM2050V`, and forwards any extra arguments to
`uv run --script`:

```bash
./run_modem_logger.sh -n 1
```

## Storing the password in macOS Keychain & running via `launchd`

[`manage_launchd.sh`](manage_launchd.sh) stores your modem password in your
macOS login Keychain (never in the `.plist` file) and manages a per-user
`launchd` LaunchAgent (`~/Library/LaunchAgents/com.otteydw.modem-logger.plist`).
Because a LaunchAgent runs inside your logged-in user session, your login
Keychain is already unlocked when macOS starts the agent on login/boot.

Save your modem password to the Keychain (prompts securely without echoing):

```bash
./manage_launchd.sh set-password
```

Install and start the background logger (e.g., every 30 seconds; prompts to
store the Keychain password if not already saved):

```bash
./manage_launchd.sh install -i 30
```

Check status, view logs, or uninstall/delete the Keychain entry:

```bash
./manage_launchd.sh status
./manage_launchd.sh logs
./manage_launchd.sh uninstall
./manage_launchd.sh delete-password
```

## Direct `uv run` usage

List supported Netgear models (or pass `--manufacturer all`):

```bash
uv run ./modem_logger.py --list
```

Take a single snapshot and append it to `modem_log.jsonl`:

```bash
uv run ./modem_logger.py -m cm1200 -n 1
```

Poll continuously every 60 seconds with credentials (via CLI flags or
`MODEM_USERNAME` / `MODEM_PASSWORD` environment variables):

```bash
MODEM_USERNAME=admin MODEM_PASSWORD='secret' uv run ./modem_logger.py -m cm2000 -i 60 -o cm2000.jsonl
```

If your modem uses a variant config (for example `cm1200`'s `modem-basic.yaml`
for HTTPS Basic Auth):

```bash
MODEM_USERNAME=admin MODEM_PASSWORD='secret' uv run ./modem_logger.py -m cm1200 --variant basic -n 1
```

### Note on `REQUESTS_CA_BUNDLE` / `CURL_CA_BUNDLE`

If your shell sets `REQUESTS_CA_BUNDLE` or `CURL_CA_BUNDLE` (common on corporate
machines with a custom CA bundle), `requests` ignores `session.verify = False`
and fails with `SSLCertVerificationError` against a modem's self-signed HTTPS
certificate. Either use `./run_modem_logger.sh` or unset those variables for the
command:

```bash
env -u REQUESTS_CA_BUNDLE -u CURL_CA_BUNDLE MODEM_USERNAME=admin MODEM_PASSWORD='secret' \
  uv run ./modem_logger.py --model CM2050V -n 1
```

## Recorded data

Each line in the output `.jsonl` file contains:

- `recorded_at`, `manufacturer`, `model`
- `connection_status`, `docsis_status`, `collector_signal`, `error`, `stats_last_reset`
- `health_info`: `health_status`, `icmp_latency_ms`, `tcp_latency_ms`, `http_latency_ms`
- `modem_data`: `downstream` channels, `upstream` channels, and `system_info`
