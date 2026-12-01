#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

# requests overrides session.verify=False when REQUESTS_CA_BUNDLE or
# CURL_CA_BUNDLE is set, which rejects the modem's self-signed HTTPS cert.
unset REQUESTS_CA_BUNDLE CURL_CA_BUNDLE

export MODEM_USERNAME="${MODEM_USERNAME:-admin}"

exec uv run --script "${SCRIPT_DIR}/modem_logger.py" --model CM2050V "$@"
