#!/usr/bin/env bash
set -euo pipefail

LABEL="com.otteydw.modem-logger"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
RUNNER="${SCRIPT_DIR}/run_modem_logger.sh"
PLIST_DIR="${HOME}/Library/LaunchAgents"
PLIST_PATH="${PLIST_DIR}/${LABEL}.plist"
OUT_LOG="${SCRIPT_DIR}/launchd.out.log"
ERR_LOG="${SCRIPT_DIR}/launchd.err.log"
GUI_DOMAIN="gui/$(id -u)"

usage() {
    cat <<EOF
Usage: $(basename "$0") <command> [options]

Manage the macOS launchd background service and Keychain password for the
cable modem logger.

Commands:
  set-password      Store or update the modem password in your login Keychain
  delete-password   Remove the modem password from your login Keychain
  install           Install and start the LaunchAgent (reads password from Keychain)
  uninstall         Stop and remove the LaunchAgent (keeps logs and Keychain item)
  status            Show LaunchAgent and Keychain status
  logs              Print the last 20 lines of launchd stdout/stderr logs

Options:
  -i, --interval SECONDS   Poll interval in seconds for install (default: 60)
  -o, --output PATH        JSONL output path for install (default: ${SCRIPT_DIR}/modem_log.jsonl)
  -u, --username USER      Modem username / Keychain account (default: \$MODEM_USERNAME or admin)
  -h, --help               Show this help message

Examples:
  ./$(basename "$0") set-password
  ./$(basename "$0") install -i 30
  ./$(basename "$0") status
  ./$(basename "$0") uninstall
EOF
}

xml_escape() {
    python3 -c 'import sys; from xml.sax.saxutils import escape; print(escape(sys.argv[1]), end="")' "$1"
}

has_keychain_password() {
    local username="$1"
    security find-generic-password -a "${username}" -s "${LABEL}" -w >/dev/null 2>&1
}

cmd_set_password() {
    local username="${MODEM_USERNAME:-admin}"

    while [[ $# -gt 0 ]]; do
        case "$1" in
            -u|--username)
                username="${2:?Missing value for $1}"
                shift 2
                ;;
            -h|--help)
                usage
                exit 0
                ;;
            *)
                echo "Unknown option: $1" >&2
                usage >&2
                exit 2
                ;;
        esac
    done

    echo "Storing password in login Keychain (service=${LABEL}, account=${username})..."
    # -w as the final flag makes security prompt securely instead of taking the password on argv.
    security add-generic-password -U -T /usr/bin/security -a "${username}" -s "${LABEL}" -w
    echo "Saved password to Keychain."
}

cmd_delete_password() {
    local username="${MODEM_USERNAME:-admin}"

    while [[ $# -gt 0 ]]; do
        case "$1" in
            -u|--username)
                username="${2:?Missing value for $1}"
                shift 2
                ;;
            -h|--help)
                usage
                exit 0
                ;;
            *)
                echo "Unknown option: $1" >&2
                usage >&2
                exit 2
                ;;
        esac
    done

    if has_keychain_password "${username}"; then
        security delete-generic-password -a "${username}" -s "${LABEL}" >/dev/null
        echo "Deleted Keychain entry (service=${LABEL}, account=${username})."
    else
        echo "No Keychain entry found (service=${LABEL}, account=${username})."
    fi
}

cmd_install() {
    local interval="60"
    local output="${SCRIPT_DIR}/modem_log.jsonl"
    local username="${MODEM_USERNAME:-admin}"

    while [[ $# -gt 0 ]]; do
        case "$1" in
            -i|--interval)
                interval="${2:?Missing value for $1}"
                shift 2
                ;;
            -o|--output)
                output="${2:?Missing value for $1}"
                shift 2
                ;;
            -u|--username)
                username="${2:?Missing value for $1}"
                shift 2
                ;;
            -h|--help)
                usage
                exit 0
                ;;
            *)
                echo "Unknown option: $1" >&2
                usage >&2
                exit 2
                ;;
        esac
    done

    if ! [[ "${interval}" =~ ^[0-9]+([.][0-9]+)?$ ]] || [[ "${interval}" == "0" ]]; then
        echo "Error: --interval must be a positive number (got '${interval}')." >&2
        exit 2
    fi

    if [[ ! -x "${RUNNER}" ]]; then
        echo "Error: runner script not found or not executable: ${RUNNER}" >&2
        exit 1
    fi

    local uv_bin
    uv_bin="$(command -v uv || true)"
    if [[ -z "${uv_bin}" ]]; then
        echo "Error: 'uv' not found on PATH." >&2
        exit 1
    fi
    local uv_dir
    uv_dir="$(dirname "${uv_bin}")"
    local launch_path="${uv_dir}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"

    if ! has_keychain_password "${username}"; then
        echo "No Keychain password found for account '${username}'."
        cmd_set_password -u "${username}"
    fi

    mkdir -p "${PLIST_DIR}"

    local esc_runner esc_interval esc_output esc_path esc_user esc_label esc_out esc_err
    esc_runner="$(xml_escape "${RUNNER}")"
    esc_interval="$(xml_escape "${interval}")"
    esc_output="$(xml_escape "${output}")"
    esc_path="$(xml_escape "${launch_path}")"
    esc_user="$(xml_escape "${username}")"
    esc_label="$(xml_escape "${LABEL}")"
    esc_out="$(xml_escape "${OUT_LOG}")"
    esc_err="$(xml_escape "${ERR_LOG}")"

    cat > "${PLIST_PATH}" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>${LABEL}</string>

    <key>ProgramArguments</key>
    <array>
        <string>${esc_runner}</string>
        <string>-i</string>
        <string>${esc_interval}</string>
        <string>-o</string>
        <string>${esc_output}</string>
    </array>

    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>${esc_path}</string>
        <key>MODEM_USERNAME</key>
        <string>${esc_user}</string>
        <key>MODEM_KEYCHAIN_SERVICE</key>
        <string>${esc_label}</string>
    </dict>

    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>

    <key>StandardOutPath</key>
    <string>${esc_out}</string>
    <key>StandardErrorPath</key>
    <string>${esc_err}</string>
</dict>
</plist>
EOF

    chmod 600 "${PLIST_PATH}"

    # Unload any prior instance before bootstrapping the updated plist.
    launchctl bootout "${GUI_DOMAIN}/${LABEL}" >/dev/null 2>&1 || true
    launchctl bootstrap "${GUI_DOMAIN}" "${PLIST_PATH}"

    echo "Installed and started ${LABEL} (every ${interval}s -> ${output})"
    echo "Plist:  ${PLIST_PATH}"
    echo "Status: $(basename "$0") status"
    echo "Logs:   tail -f \"${OUT_LOG}\" \"${ERR_LOG}\""
}

cmd_uninstall() {
    if launchctl print "${GUI_DOMAIN}/${LABEL}" >/dev/null 2>&1; then
        launchctl bootout "${GUI_DOMAIN}/${LABEL}"
        echo "Stopped ${LABEL}."
    else
        echo "${LABEL} was not running."
    fi

    if [[ -f "${PLIST_PATH}" ]]; then
        rm -f "${PLIST_PATH}"
        echo "Removed ${PLIST_PATH}."
    else
        echo "Plist not found at ${PLIST_PATH}."
    fi
}

cmd_status() {
    local username="${MODEM_USERNAME:-admin}"
    while [[ $# -gt 0 ]]; do
        case "$1" in
            -u|--username)
                username="${2:?Missing value for $1}"
                shift 2
                ;;
            *)
                echo "Unknown option: $1" >&2
                usage >&2
                exit 2
                ;;
        esac
    done

    if has_keychain_password "${username}"; then
        echo "Keychain entry: present (service=${LABEL}, account=${username})"
    else
        echo "Keychain entry: missing (service=${LABEL}, account=${username})"
    fi

    if [[ -f "${PLIST_PATH}" ]]; then
        echo "Plist installed: ${PLIST_PATH}"
    else
        echo "Plist not installed: ${PLIST_PATH}"
    fi

    if launchctl print "${GUI_DOMAIN}/${LABEL}" >/dev/null 2>&1; then
        launchctl print "${GUI_DOMAIN}/${LABEL}" | grep -E "state =|pid =|last exit code =" || true
    else
        echo "Service state: not loaded"
    fi
}

cmd_logs() {
    for log_file in "${OUT_LOG}" "${ERR_LOG}"; do
        echo "==> ${log_file} <=="
        if [[ -f "${log_file}" ]]; then
            tail -n 20 "${log_file}"
        else
            echo "(no log file yet)"
        fi
    done
}

if [[ $# -lt 1 ]]; then
    usage >&2
    exit 2
fi

case "$1" in
    set-password)
        shift
        cmd_set_password "$@"
        ;;
    delete-password)
        shift
        cmd_delete_password "$@"
        ;;
    install)
        shift
        cmd_install "$@"
        ;;
    uninstall)
        shift
        cmd_uninstall "$@"
        ;;
    status)
        shift
        cmd_status "$@"
        ;;
    logs)
        shift
        cmd_logs "$@"
        ;;
    -h|--help|help)
        usage
        ;;
    *)
        echo "Unknown command: $1" >&2
        usage >&2
        exit 2
        ;;
esac
