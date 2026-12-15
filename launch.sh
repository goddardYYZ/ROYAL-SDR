#!/usr/bin/env bash
# Prefer Kitty for interactive desktop sessions without changing system defaults.
set -eu
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
app="$root/royal_sdr.py"

# Keep CLI output in the caller's terminal, including scripts and pipelines.
for arg in "$@"; do
    case "$arg" in
        --version|--help|-h) exec python3 "$app" "$@" ;;
    esac
done

# Do not open windows on remote/headless sessions, in multiplexers,
# or from an existing Kitty window.
if [[ ${ROYAL_SDR_TERMINAL:-kitty} != current &&
      -t 0 && -t 1 &&
      -z ${SSH_CONNECTION:-} && -z ${SSH_TTY:-} &&
      -z ${TMUX:-} && -z ${STY:-} &&
      -z ${KITTY_WINDOW_ID:-} && ${TERM:-} != xterm-kitty &&
      ( -n ${DISPLAY:-} || -n ${WAYLAND_DISPLAY:-} ) ]]; then
    if command -v kitty >/dev/null 2>&1; then
        exec kitty python3 "$app" "$@"
    fi
    printf 'Kitty not installed; using current terminal. Native photographs may be unavailable.\n' >&2
fi

exec python3 "$app" "$@"
