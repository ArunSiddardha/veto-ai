#!/bin/sh
# Installs Veto and switches it on in Claude Code. macOS and Linux.
# It puts everything in ~/.veto, adds a hook to ~/.claude/settings.json (after saving a copy), and never uses sudo.
#   --no-setup   install only, don't touch Claude Code's settings
#   --no-learn   leave learning off
#   --no-jobs    leave the request check off (a second model, 273 MB)
#   --no-undo    keep no copies of the files a command changes
set -eu

SOURCE="${VETO_SOURCE:-veto-ai[model] @ https://github.com/ArunSiddardha/veto-ai/archive/refs/heads/release.tar.gz}"
ROOT="$HOME/.veto"; APP="$ROOT/app"

say() { printf '%s\n' "$*"; }
good() { "$1" -c 'import sys, venv, ensurepip; sys.exit(not (3, 10) <= sys.version_info[:2] <= (3, 14))' >/dev/null 2>&1; }

with_python() {
    for p in python3.13 python3.12 python3.11 python3.14 python3.10 python3; do
        if command -v "$p" >/dev/null 2>&1 && good "$p"; then
            say "Using $("$p" --version) from $(command -v "$p")"
            "$p" -m venv --clear "$APP" && "$APP/bin/python" -m pip install --quiet --no-cache-dir --disable-pip-version-check "$SOURCE" && return 0
            say "That didn't work, so trying a separate Python."; return 1
        fi
    done
    return 1
}

with_uv() {
    say "No suitable Python here, so fetching one into $ROOT with uv (https://astral.sh/uv). Your own Python isn't changed."
    UV="$(command -v uv || true)"
    if [ -z "$UV" ]; then
        curl -LsSf https://astral.sh/uv/install.sh -o "$ROOT/uv-install.sh"
        UV_INSTALL_DIR="$ROOT/uv" UV_NO_MODIFY_PATH=1 sh "$ROOT/uv-install.sh" >/dev/null 2>&1; UV="$ROOT/uv/uv"
    fi
    UV_NO_CACHE=1 UV_PYTHON_INSTALL_DIR="$ROOT/python" "$UV" venv --quiet --clear --seed --python 3.12 "$APP"
    "$APP/bin/python" -m pip install --quiet --no-cache-dir --disable-pip-version-check "$SOURCE"
}

main() {
    setup=yes; learn=; jobs=; undo=
    for a in "$@"; do case "$a" in
        --no-setup) setup=no ;; --no-learn) learn=--no-learn ;; --no-jobs) jobs=--no-jobs ;; --no-undo) undo=--no-undo ;;
        *) say "Unknown option $a. Use --no-setup, --no-learn, --no-jobs or --no-undo."; exit 1 ;;
    esac; done
    case "$(uname -s)" in Darwin|Linux) ;; *) say "This installer is for macOS and Linux. On Windows run: pip install veto-ai, then: veto setup claude"; exit 1 ;; esac
    mkdir -p "$ROOT"; chmod 700 "$ROOT"
    say "Installing Veto in $APP"
    with_python || with_uv
    "$APP/bin/veto" --version >/dev/null
    veto="$APP/bin/veto"
    mkdir -p "$HOME/.local/bin"
    if [ ! -e "$HOME/.local/bin/veto" ] || [ -L "$HOME/.local/bin/veto" ]; then ln -sf "$APP/bin/veto" "$HOME/.local/bin/veto"; fi
    case ":$PATH:" in *":$HOME/.local/bin:"*) veto=veto ;; esac
    if [ "$setup" = yes ] && { [ -d "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" ] || command -v claude >/dev/null 2>&1; }; then
        "$APP/bin/veto" setup claude $learn $jobs $undo
    else
        "$APP/bin/veto" download
        say "Veto is installed. Next: $veto setup claude   (or codex, gemini, cursor, copilot)"
    fi
    [ "$veto" = veto ] || say "To type just 'veto', add $HOME/.local/bin to your PATH. Until then, use $veto"
}

main "$@"
