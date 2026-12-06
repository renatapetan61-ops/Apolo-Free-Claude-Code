#!/usr/bin/env bash
set -Eeuo pipefail

REPO="https://github.com/renatapetan61-ops/Apolo-Free-Claude-Code.git"
DEST="${AFCC_INSTALL_DIR:-$HOME/Apolo-Free-Claude-Code}"

say() { printf '\n[AFCC] %s\n' "$*"; }
fail() { say "ERRO: $*"; exit 1; }

command -v git >/dev/null 2>&1 || fail "Git não encontrado. Instale Git primeiro."
command -v curl >/dev/null 2>&1 || fail "curl não encontrado."

# Prefer the Ubuntu/Debian glibc Python when running inside Termux/Proot.
PYTHON=""
for candidate in /usr/bin/python3 python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    candidate_path="$(command -v "$candidate")"
    if "$candidate_path" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,11) and sys.platform == "linux" else 1)' 2>/dev/null; then
      PYTHON="$candidate_path"
      break
    fi
  fi
done
[ -n "$PYTHON" ] || fail "Python 3.11+ Linux não encontrado. Em Termux/Proot, use o Python do Ubuntu/Debian (glibc), não o Python Android do Termux."

say "Python selecionado: $("$PYTHON" --version) ($PYTHON)"
if [ -d "$DEST/.git" ]; then
  say "Repositório já existe em $DEST; atualizando..."
  git -C "$DEST" fetch --prune origin main
  git -C "$DEST" checkout main
  git -C "$DEST" merge --ff-only origin/main
else
  say "Clonando repositório oficial..."
  git clone --depth 1 "$REPO" "$DEST"
fi

cd "$DEST"
if [ ! -d .venv-linux ]; then
  "$PYTHON" -m venv .venv-linux
fi
# A venv is tied to its interpreter; do not silently reuse the Android Python venv.
source .venv-linux/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .

say "Instalação concluída."
say "Ative com: source '$DEST/.venv-linux/bin/activate'"
say "Inicie com: afcc serve"
say "Atualize com: afcc --update"
