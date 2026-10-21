# ssh-socks-proxy

A macOS menu bar app that manages an SSH SOCKS5 proxy tunnel to a configured SSH host.

- 🟢 in the menu bar = proxy is **connected**
- 🔴 in the menu bar = proxy is **down**
- 🟡 = transitioning

## Requirements

- [uv](https://docs.astral.sh/uv/)
- SSH access to the configured host, using an SSH config alias or hostname

## Usage

Copy the example configuration to a user-local location and set the SSH host:

```bash
mkdir -p ~/.config/ssh-socks-proxy
cp config.example.yaml ~/.config/ssh-socks-proxy/config.yaml
$EDITOR ~/.config/ssh-socks-proxy/config.yaml
```

Launch detached from the terminal:

```bash
./launch.sh
```

Or run directly (terminal stays open, useful for debugging):

```bash
uv run proxy_app.py
```

### Configuration lookup

The app checks these paths in order:

1. `SSH_SOCKS_PROXY_CONFIG`, when set
2. `~/.config/ssh-socks-proxy/config.yaml`

The SSH host is required. The project does not load a configuration file from its checkout; keep host-specific settings in the user config or provide an explicit path through the environment variable.

```yaml
ssh:
  host: your-ssh-host       # SSH config alias or hostname
  socks_port: 1080          # Local port for the SOCKS5 proxy
  extra_args: []            # Optional extra SSH args

app:
  check_interval: 30         # Seconds between tunnel health checks
  reconnect_on_drop: true    # Automatically reconnect if the tunnel drops
```

## How it works

The tunnel is started with the configured host and port:

```bash
ssh -N -D <socks_port> -o ExitOnForwardFailure=yes \
  -o ServerAliveInterval=15 -o ServerAliveCountMax=3 <ssh_host>
```

- `-N` — no remote shell; pure port forwarding
- `-D` — opens a local SOCKS5 listener
- `ServerAliveInterval` and `ServerAliveCountMax` — detect dead connections

A background thread checks tunnel health every `check_interval` seconds and can auto-reconnect if the tunnel drops. Choosing **Quit** stops the managed SSH tunnel before the menu bar app exits.

## Logs

Logs are written to `proxy_app.log` in the project directory. Click **View Log** in the menu to open them.

## Auto-start on login (optional)

Create a launchd plist using the absolute path to this checkout. Replace `/path/to/ssh-socks-proxy` with the local project path:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.example.ssh-socks-proxy</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/env</string>
        <string>uv</string>
        <string>run</string>
        <string>--project</string>
        <string>/path/to/ssh-socks-proxy</string>
        <string>proxy_app.py</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>WorkingDirectory</key>
    <string>/path/to/ssh-socks-proxy</string>
    <key>StandardOutPath</key>
    <string>/dev/null</string>
    <key>StandardErrorPath</key>
    <string>/dev/null</string>
</dict>
</plist>
```

Then load it:

```bash
launchctl load ~/Library/LaunchAgents/com.example.ssh-socks-proxy.plist
```
