#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

# requests overrides session.verify=False when REQUESTS_CA_BUNDLE or
# CURL_CA_BUNDLE is set, which rejects the modem's self-signed HTTPS cert.
unset REQUESTS_CA_BUNDLE CURL_CA_BUNDLE

export MODEM_USERNAME="${MODEM_USERNAME:-admin}"
KEYCHAIN_SERVICE="${MODEM_KEYCHAIN_SERVICE:-com.otteydw.modem-logger}"

if [[ -z "${MODEM_PASSWORD:-}" ]] && command -v security >/dev/null 2>&1; then
    if kc_pass="$(security find-generic-password -a "${MODEM_USERNAME}" -s "${KEYCHAIN_SERVICE}" -w 2>/dev/null)"; then
        export MODEM_PASSWORD="${kc_pass}"
    fi
    unset kc_pass
fi

exec uv run --script "${SCRIPT_DIR}/modem_logger.py" --model CM2050V "$@"
