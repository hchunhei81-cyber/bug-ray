#!/usr/bin/env bash
# Proof-Driven Agent Engineering Skills Suite — Cross-Platform Installer (install.sh)
# Supports:
#   1. Local repo install (when executed next to ./skills/)
#   2. Remote one-click install (`curl -fsSL https://raw.githubusercontent.com/hchunhei81-cyber/bug-ray/main/agent-engineering-skills/install.sh | bash`)
#   3. Idempotent symlink mounting across Claude Code, Cursor, Google Antigravity, Windsurf, and ~/.agents/skills/
#   4. Global CLI registration (`~/.local/bin/agent-cp` and `/usr/local/bin/agent-cp` when writable)
#   5. `--repo <owner/repo>`, `--with-hooks`, `--project-rules`, `--uninstall`, `--target-dir <dir>`

set -euo pipefail

DEFAULT_REPO="hchunhei81-cyber/bug-ray"
DEFAULT_BRANCH="main"
REPO="${AGENT_SKILLS_REPO:-$DEFAULT_REPO}"
BRANCH="${AGENT_SKILLS_BRANCH:-$DEFAULT_BRANCH}"
INSTALL_DIR="${AGENT_SKILLS_HOME:-$HOME/.agent-engineering-skills}"
UNINSTALL=0
WITH_HOOKS=0
PROJECT_RULES=0

SKILLS=(
  "deep-debug"
  "arch-guard"
  "perf-xray"
  "safe-migrator"
  "symbol-atlas"
  "red-team-reviewer"
  "skill-evolver"
  "control-plane"
)

# Color helpers (auto-disabled on non-TTY)
if [ -t 1 ]; then
  C_RESET="\033[0m"
  C_BLUE="\033[1;34m"
  C_GREEN="\033[1;32m"
  C_YELLOW="\033[1;33m"
  C_RED="\033[1;31m"
else
  C_RESET=""
  C_BLUE=""
  C_GREEN=""
  C_YELLOW=""
  C_RED=""
fi

log_info()  { printf "%b[info]%b %s\n" "$C_BLUE" "$C_RESET" "$*"; }
log_ok()    { printf "%b[ ok ]%b %s\n" "$C_GREEN" "$C_RESET" "$*"; }
log_warn()  { printf "%b[warn]%b %s\n" "$C_YELLOW" "$C_RESET" "$*"; }
log_err()   { printf "%b[err ]%b %s\n" "$C_RED" "$C_RESET" "$*" >&2; }

usage() {
  cat <<EOF
Usage: install.sh [OPTIONS]

Options:
  --repo <owner/repo>    Override GitHub source repository (default: ${DEFAULT_REPO})
  --branch <name>        Override git branch (default: ${DEFAULT_BRANCH})
  --target-dir <dir>     Install directory (default: ~/.agent-engineering-skills)
  --with-hooks           Merge Claude Code hooks into ~/.claude/settings.json
  --project-rules        If inside a git repo, generate .cursor/rules/*.mdc symlinks
  --uninstall            Cleanly remove all installed symlinks and install directory
  -h, --help             Show this help message
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --repo)
      [ $# -ge 2 ] || { log_err "--repo requires an argument"; exit 1; }
      REPO="$2"; shift 2 ;;
    --branch)
      [ $# -ge 2 ] || { log_err "--branch requires an argument"; exit 1; }
      BRANCH="$2"; shift 2 ;;
    --target-dir)
      [ $# -ge 2 ] || { log_err "--target-dir requires an argument"; exit 1; }
      INSTALL_DIR="$2"; shift 2 ;;
    --with-hooks)
      WITH_HOOKS=1; shift ;;
    --project-rules)
      PROJECT_RULES=1; shift ;;
    --uninstall)
      UNINSTALL=1; shift ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      log_err "Unknown option: $1"; usage; exit 1 ;;
  esac
done

HOST_SKILL_DIRS=(
  "$HOME/.claude/skills"
  "$HOME/.cursor/skills"
  "$HOME/.gemini/config/skills"
  "$HOME/.gemini/antigravity/skills"
  "$HOME/.codeium/windsurf/skills"
  "$HOME/.agents/skills"
)

do_uninstall() {
  log_info "Uninstalling Agent Engineering Skills Suite..."
  for hdir in "${HOST_SKILL_DIRS[@]}"; do
    for s in "${SKILLS[@]}"; do
      target="$hdir/$s"
      if [ -L "$target" ] || [ -e "$target" ]; then
        if [ -L "$target" ]; then
          rm -f "$target"
          log_ok "Removed symlink: $target"
        fi
      fi
    done
  done

  for bin_link in "$HOME/.local/bin/agent-cp" "/usr/local/bin/agent-cp"; do
    if [ -L "$bin_link" ]; then
      rm -f "$bin_link" 2>/dev/null || true
      log_ok "Removed CLI symlink: $bin_link"
    fi
  done

  if [ -d "$INSTALL_DIR" ]; then
    rm -rf "$INSTALL_DIR"
    log_ok "Removed install directory: $INSTALL_DIR"
  fi
  log_ok "Uninstall complete."
  exit 0
}

if [ "$UNINSTALL" -eq 1 ]; then
  do_uninstall
fi

# Determine script directory (handles `curl ... | bash` where BASH_SOURCE may be empty)
SCRIPT_SRC="${BASH_SOURCE[0]:-}"
LOCAL_REPO_DIR=""
if [ -n "$SCRIPT_SRC" ] && [ -f "$SCRIPT_SRC" ]; then
  CAND_DIR="$(cd "$(dirname "$SCRIPT_SRC")" && pwd)"
  if [ -d "$CAND_DIR/skills" ] && [ -f "$CAND_DIR/bin/agent-cp" ]; then
    LOCAL_REPO_DIR="$CAND_DIR"
  fi
fi

SOURCE_ROOT=""
if [ -n "$LOCAL_REPO_DIR" ]; then
  log_info "Local mode detected: installing from $LOCAL_REPO_DIR"
  SOURCE_ROOT="$LOCAL_REPO_DIR"
else
  log_info "Remote mode detected: fetching https://github.com/${REPO}.git (branch: ${BRANCH})"
  TMP_DIR="$(mktemp -d 2>/dev/null || mktemp -d -t agent_skills)"
  trap 'rm -rf "$TMP_DIR"' EXIT

  if command -v git >/dev/null 2>&1; then
    git clone --depth 1 --branch "$BRANCH" "https://github.com/${REPO}.git" "$TMP_DIR/repo"
  else
    log_warn "git not found — falling back to zipball download via curl/wget + Python zipfile."
    ZIP_URL="https://github.com/${REPO}/archive/refs/heads/${BRANCH}.zip"
    ZIP_FILE="$TMP_DIR/repo.zip"
    if command -v curl >/dev/null 2>&1; then
      curl -fsSL "$ZIP_URL" -o "$ZIP_FILE"
    elif command -v wget >/dev/null 2>&1; then
      wget -qO "$ZIP_FILE" "$ZIP_URL"
    else
      log_err "Neither git, curl, nor wget is available. Cannot download repository."
      exit 1
    fi
    python3 - "$ZIP_FILE" "$TMP_DIR/extract" <<'PY'
import sys, zipfile
zip_path, out_dir = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(zip_path, "r") as zf:
    zf.extractall(out_dir)
PY
    EXTRACTED="$(find "$TMP_DIR/extract" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
    mv "$EXTRACTED" "$TMP_DIR/repo"
  fi

  mkdir -p "$(dirname "$INSTALL_DIR")"
  if [ -d "$INSTALL_DIR" ]; then
    rm -rf "$INSTALL_DIR"
  fi
  mv "$TMP_DIR/repo" "$INSTALL_DIR"
  if [ -d "$INSTALL_DIR/agent-engineering-skills/skills" ]; then
    SOURCE_ROOT="$INSTALL_DIR/agent-engineering-skills"
  else
    SOURCE_ROOT="$INSTALL_DIR"
  fi
  log_ok "Installed suite to $SOURCE_ROOT"
fi

# Ensure executable bits on scripts & CLI wrapper
chmod +x "$SOURCE_ROOT/bin/agent-cp" 2>/dev/null || true
chmod +x "$SOURCE_ROOT"/skills/*/scripts/*.py 2>/dev/null || true

# Mount all 8 skills across all supported AI coding platforms
for hdir in "${HOST_SKILL_DIRS[@]}"; do
  mkdir -p "$hdir"
  for s in "${SKILLS[@]}"; do
    src="$SOURCE_ROOT/skills/$s"
    dst="$hdir/$s"
    if [ -d "$src" ]; then
      ln -snf "$src" "$dst"
    fi
  done
  log_ok "Mounted ${#SKILLS[@]} skills -> $hdir"
done

# Register global `agent-cp` CLI command
mkdir -p "$HOME/.local/bin"
ln -snf "$SOURCE_ROOT/bin/agent-cp" "$HOME/.local/bin/agent-cp"
log_ok "Registered CLI -> $HOME/.local/bin/agent-cp"

if [ -d "/usr/local/bin" ] && [ -w "/usr/local/bin" ]; then
  ln -snf "$SOURCE_ROOT/bin/agent-cp" "/usr/local/bin/agent-cp" 2>/dev/null || true
  log_ok "Registered CLI -> /usr/local/bin/agent-cp"
fi

# Optional: merge Claude Code hooks into ~/.claude/settings.json
if [ "$WITH_HOOKS" -eq 1 ]; then
  HOOKS_SRC="$SOURCE_ROOT/hooks/claude-code-settings.example.json"
  CLAUDE_SETTINGS="$HOME/.claude/settings.json"
  if [ -f "$HOOKS_SRC" ]; then
    mkdir -p "$HOME/.claude"
    python3 - "$HOOKS_SRC" "$CLAUDE_SETTINGS" <<'PY'
import json, sys
from pathlib import Path

src_path, dst_path = Path(sys.argv[1]), Path(sys.argv[2])
src_hooks = json.loads(src_path.read_text(encoding="utf-8")).get("hooks", {})
if dst_path.exists():
    existing = json.loads(dst_path.read_text(encoding="utf-8"))
else:
    existing = {}
existing.setdefault("hooks", {})
for event_name, entries in src_hooks.items():
    existing["hooks"][event_name] = entries
dst_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY
    log_ok "Merged Claude Code hooks -> $CLAUDE_SETTINGS"
  else
    log_warn "Hooks template not found at $HOOKS_SRC"
  fi
fi

# Optional: generate project-level Cursor rules if inside a git repository
if [ "$PROJECT_RULES" -eq 1 ]; then
  if command -v git >/dev/null 2>&1 && git rev-parse --show-toplevel >/dev/null 2>&1; then
    GIT_TOP="$(git rev-parse --show-toplevel)"
    mkdir -p "$GIT_TOP/.cursor/rules"
    for s in "${SKILLS[@]}"; do
      if [ -f "$SOURCE_ROOT/skills/$s/SKILL.md" ]; then
        ln -snf "$SOURCE_ROOT/skills/$s/SKILL.md" "$GIT_TOP/.cursor/rules/$s.mdc"
      fi
    done
    log_ok "Linked Cursor project rules -> $GIT_TOP/.cursor/rules/*.mdc"
  else
    log_warn "--project-rules ignored (current directory is not a Git repository)."
  fi
fi

# PATH hint if ~/.local/bin is not present
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *)
    log_warn "$HOME/.local/bin is not in your PATH. Add this line to your shell profile (~/.zshrc or ~/.bashrc):"
    printf '  export PATH="$HOME/.local/bin:$PATH"\n'
    ;;
esac

log_ok "Installation complete! Try: agent-cp audit ."
