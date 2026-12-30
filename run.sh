#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO_ROOT"

PORT="${PORT:-8787}"
HOST="${HOST:-127.0.0.1}"
NO_OPEN=0
DO_REFRESH=0
MODE="serve"
CAL_MARKET="ALL"

usage() {
  cat <<'EOF'
Usage: ./run.sh [options]

Options:
  (no args)                 Check calibration status, build UI if needed, start server & open browser
  --no-open                 Start server without auto-opening the browser
  --lan                     Listen on 0.0.0.0 for Android phone sync (shows LAN/Tailscale URL & PIN)
  --port <N>                Override server port (default: 8787)
  --refresh                 Refresh NSE & NASDAQ OHLC data from Yahoo Finance before starting
  --calibrate [NSE|NASDAQ|ALL]
                            Run quantitative self-calibration in terminal and exit (no server)
  --status                  Print calibration status and reminders, then exit
  -h, --help                Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-open)
      NO_OPEN=1
      shift
      ;;
    --lan)
      HOST="0.0.0.0"
      shift
      ;;
    --port)
      PORT="${2:?--port requires a port number}"
      shift 2
      ;;
    --refresh)
      DO_REFRESH=1
      shift
      ;;
    --calibrate)
      MODE="calibrate"
      if [[ $# -ge 2 && "$2" != --* ]]; then
        CAL_MARKET="$(printf '%s' "$2" | tr '[:lower:]' '[:upper:]')"
        shift 2
      else
        CAL_MARKET="ALL"
        shift
      fi
      ;;
    --status)
      MODE="status"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage
      exit 1
      ;;
  esac
done

case "$MODE" in
  status)
    echo "Calibration Status:"
    python3 app/calibrator.py --market ALL --status
    exit 0
    ;;
  calibrate)
    case "$CAL_MARKET" in
      NSE|NASDAQ|ALL) ;;
      *)
        echo "Invalid market '$CAL_MARKET' (use NSE, NASDAQ, or ALL)." >&2
        exit 1
        ;;
    esac
    exec python3 app/calibrator.py --market "$CAL_MARKET" --run
    ;;
esac

echo "=== Dual-Market Scanner & Portfolio (NSE | NASDAQ) ==="
echo "Calibration check:"
python3 app/calibrator.py --market ALL --status

if [[ "$DO_REFRESH" -eq 1 ]]; then
  echo "Refreshing OHLC data for NSE & NASDAQ..."
  python3 app/server.py --refresh-only
fi

if [[ ! -f "app/web/dist/index.html" ]]; then
  echo "Frontend bundle missing — building app/web..."
  (cd app/web && npm run build)
fi

if command -v lsof >/dev/null 2>&1; then
  if lsof -iTCP:"$PORT" -sTCP:LISTEN -t >/dev/null 2>&1; then
    echo "Port $PORT is already in use. Stop the existing server or pass --port <N>." >&2
    exit 1
  fi
fi

URL="http://127.0.0.1:${PORT}"
if [[ "$HOST" == "0.0.0.0" ]]; then
  echo "LAN sync mode enabled (binding 0.0.0.0:${PORT}):"
  PORT="$PORT" python3 app/server.py --print-lan-info
  echo "For offline Android PWA (HTTPS): tailscale serve --bg ${PORT}"
  if command -v tailscale >/dev/null 2>&1; then
    tailscale status --self --json 2>/dev/null | python3 -c "import json,sys; d=json.load(sys.stdin); dns=(d.get('Self',{}).get('DNSName') or '').rstrip('.'); print(f'Tailscale HTTPS: https://{dns}') if dns else None" 2>/dev/null || true
  fi
fi
echo "Starting server at ${URL} (press Ctrl+C to stop)"

if [[ "$NO_OPEN" -eq 0 ]] && command -v open >/dev/null 2>&1; then
  (sleep 1 && open "$URL" >/dev/null 2>&1 || true) &
fi

export PORT HOST
exec python3 app/server.py
