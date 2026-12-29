#!/usr/bin/env bash
set -euo pipefail

# YtDown Linux installer / updater / uninstaller via Kpitan Apps (no sudo required)

PORTAL_URL="${YTDOWN_PORTAL_URL:-https://kpitan022.github.io/apps}"
CATALOG_URL="${YTDOWN_CATALOG_URL:-${PORTAL_URL%/}/apps.json}"
APP_ID="${YTDOWN_APP_ID:-yt-down}"
REPO="${YTDOWN_REPO:-kpitan022/apps}"
TAG_PREFIX="${YTDOWN_TAG_PREFIX:-yt-down-}"
INSTALL_DIR="${YTDOWN_INSTALL_DIR:-$HOME/.local/opt/ytdown}"
BIN_DIR="${YTDOWN_BIN_DIR:-$HOME/.local/bin}"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_DESKTOP_ID="com.kpitan.yt-down"
DESKTOP_FILE="$DATA_HOME/applications/${APP_DESKTOP_ID}.desktop"
LEGACY_DESKTOP_FILE="$DATA_HOME/applications/ytdown.desktop"
ICON_FILE="$DATA_HOME/icons/hicolor/512x512/apps/${APP_DESKTOP_ID}.png"
LEGACY_ICON_FILE="$DATA_HOME/icons/hicolor/256x256/apps/ytdown.png"
VERSION_FILE="$INSTALL_DIR/.version"

SCRIPT_SOURCE="${BASH_SOURCE[0]:-}"
if [ -n "$SCRIPT_SOURCE" ] && [ -f "$SCRIPT_SOURCE" ]; then
  SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_SOURCE")" && pwd)"
else
  SCRIPT_DIR=""
fi

TARGET_VERSION=""
LOCAL_FILE=""
MODE="install"

usage() {
  cat << 'EOF'
YtDown Linux installer & updater (user-local, no sudo required)

Usage:
  curl -fsSL https://kpitan022.github.io/apps/install/ytdown.sh | bash
  ./ytdown.sh [options]

Options:
  -v, --version <tag>   Install/update to a specific version or tag (e.g. v2.0.0-rc.2)
      --file <path>     Install/update from a local .tar.gz archive (offline)
      --check, --status Show installed version and latest Linux release
      --uninstall       Remove YtDown binaries, launcher, and desktop entry
  -h, --help            Show this help message

Environment overrides:
  YTDOWN_PORTAL_URL     Portal URL (default: https://kpitan022.github.io/apps)
  YTDOWN_CATALOG_URL    apps.json URL (default: <portal>/apps.json)
  YTDOWN_REPO           GitHub releases repo (default: kpitan022/apps)
  YTDOWN_INSTALL_DIR    Install directory (default: ~/.local/opt/ytdown)
  YTDOWN_BIN_DIR        Launcher directory (default: ~/.local/bin)

Examples:
  curl -fsSL https://kpitan022.github.io/apps/install/ytdown.sh | bash
  curl -fsSL https://kpitan022.github.io/apps/install/ytdown.sh | bash -s -- --check
  curl -fsSL https://kpitan022.github.io/apps/install/ytdown.sh | bash -s -- --version v2.0.0-rc.2
  curl -fsSL https://kpitan022.github.io/apps/install/ytdown.sh | bash -s -- --uninstall
EOF
}

die() {
  echo "ERROR: $*" >&2
  exit 1
}

while [ $# -gt 0 ]; do
  case "$1" in
    -v|--version)
      [ $# -ge 2 ] || die "Missing argument for $1"
      TARGET_VERSION="$2"
      shift 2
      ;;
    --file)
      [ $# -ge 2 ] || die "Missing argument for $1"
      LOCAL_FILE="$2"
      shift 2
      ;;
    --check|--status)
      MODE="check"
      shift
      ;;
    --uninstall)
      MODE="uninstall"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      die "Unknown option: $1 (try --help)"
      ;;
  esac
done

refresh_desktop_caches() {
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DATA_HOME/applications" >/dev/null 2>&1 || true
  fi
  if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$DATA_HOME/icons/hicolor" >/dev/null 2>&1 || true
  fi
  if command -v kbuildsycoca6 >/dev/null 2>&1; then
    kbuildsycoca6 >/dev/null 2>&1 || true
  elif command -v kbuildsycoca5 >/dev/null 2>&1; then
    kbuildsycoca5 >/dev/null 2>&1 || true
  fi
}

if [ "$MODE" = "uninstall" ]; then
  rm -rf "$INSTALL_DIR"
  rm -f "$BIN_DIR/ytdown" "$DESKTOP_FILE" "$LEGACY_DESKTOP_FILE" "$ICON_FILE" "$LEGACY_ICON_FILE"
  refresh_desktop_caches
  echo "YtDown uninstalled."
  echo "Note: user preferences and history DB in $DATA_HOME were preserved."
  exit 0
fi

OS_NAME="$(uname -s)"
ARCH_NAME="$(uname -m)"
[ "$OS_NAME" = "Linux" ] || die "This installer supports Linux only (detected: $OS_NAME)."
[ "$ARCH_NAME" = "x86_64" ] || die "Only x86_64 Linux builds are currently published (detected: $ARCH_NAME)."

command -v tar >/dev/null 2>&1 || die "'tar' is required."
command -v python3 >/dev/null 2>&1 || die "'python3' is required."

installed_version() {
  if [ -f "$VERSION_FILE" ]; then
    cat "$VERSION_FILE"
  else
    echo ""
  fi
}

normalize_ver() {
  local raw="${1#"$TAG_PREFIX"}"
  raw="${raw#v}"
  if [ -n "$raw" ]; then
    printf 'v%s' "$raw"
  fi
}

has_gh_auth() {
  command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1
}

fetch_catalog_json() {
  command -v curl >/dev/null 2>&1 || die "'curl' is required."
  curl -fsSL "$CATALOG_URL" 2>/dev/null || return 1
}

parse_catalog_linux_asset() {
  local json_file="$1"
  python3 - "$json_file" "$APP_ID" "$PORTAL_URL" << 'PY'
import json
import sys

json_path, app_id, portal_url = sys.argv[1], sys.argv[2], sys.argv[3].rstrip("/")
with open(json_path, "r", encoding="utf-8") as fh:
    data = json.load(fh)

app = next((a for a in (data.get("apps") or []) if a.get("id") == app_id), None)
if not app:
    sys.exit(2)
desktop = app.get("desktop") or {}
platforms = desktop.get("platforms") or []
tarball = next(
    (p for p in platforms if p.get("os") == "linux" and str(p.get("asset") or "").endswith(".tar.gz")),
    None,
)
if not tarball:
    sys.exit(3)

ver = str(desktop.get("version") or "").lstrip("v")
ver_tag = f"v{ver}" if ver else str(desktop.get("release_tag") or "")
asset_name = str(tarball.get("asset") or "")
asset_url = str(tarball.get("url") or "")
asset_sha = str(tarball.get("sha256") or "").strip().lower()
icon_rel = str(app.get("icon") or "").lstrip("/")
icon_url = f"{portal_url}/{icon_rel}" if icon_rel else ""
print(f"{ver_tag}\t{asset_name}\t{asset_url}\t{asset_sha}\t{icon_url}")
PY
}

fetch_releases_json() {
  local api_path="repos/${REPO}/releases?per_page=40"
  if has_gh_auth; then
    gh api "$api_path" 2>/dev/null || return 1
    return 0
  fi
  command -v curl >/dev/null 2>&1 || die "Either authenticated 'gh' CLI or 'curl' is required."
  local token="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
  local -a curl_args=(-fsSL -H "Accept: application/vnd.github+json")
  if [ -n "$token" ]; then
    curl_args+=(-H "Authorization: Bearer ${token}")
  fi
  curl "${curl_args[@]}" "https://api.github.com/${api_path}" 2>/dev/null || return 1
}

select_release_asset_by_version() {
  local json_file="$1"
  python3 - "$json_file" "$TARGET_VERSION" "$TAG_PREFIX" << 'PY'
import json
import sys

json_path, target_ver, tag_prefix = sys.argv[1], sys.argv[2].strip(), sys.argv[3]
with open(json_path, "r", encoding="utf-8") as fh:
    releases = json.load(fh)

if not isinstance(releases, list):
    sys.exit(2)

clean = target_ver
if clean.startswith(tag_prefix):
    clean = clean[len(tag_prefix):]
norm = clean.lstrip("v")
candidates = {target_ver, norm, f"v{norm}", f"{tag_prefix}{norm}", f"{tag_prefix}v{norm}"}

for rel in releases:
    tag = str(rel.get("tag_name") or "")
    if tag not in candidates:
        continue
    assets = rel.get("assets") or []
    tarball = next((a for a in assets if str(a.get("name") or "").endswith("-linux-x86_64.tar.gz")), None)
    sums = next((a for a in assets if str(a.get("name") or "") == "SHA256SUMS.txt"), None)
    if not tarball:
        sys.exit(3)
    t_name = str(tarball.get("name") or "")
    t_url = str(tarball.get("browser_download_url") or "")
    s_name = str(sums.get("name") or "") if sums else ""
    s_url = str(sums.get("browser_download_url") or "") if sums else ""
    print(f"{tag}\t{t_name}\t{t_url}\t{s_name}\t{s_url}")
    sys.exit(0)
sys.exit(4)
PY
}

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/ytdown-install.XXXXXX")"
BACKUP_DIR=""
cleanup() {
  rm -rf "$TMP_DIR"
  if [ -n "$BACKUP_DIR" ] && [ -d "$BACKUP_DIR" ]; then
    rm -rf "$BACKUP_DIR"
  fi
}
trap cleanup EXIT

OLD_VER="$(installed_version)"

if [ "$MODE" = "check" ]; then
  if [ -n "$OLD_VER" ]; then
    echo "Installed version: $OLD_VER"
  else
    echo "Installed version: not installed"
  fi
  if [ -n "$TARGET_VERSION" ]; then
    RELEASES_JSON="$TMP_DIR/releases.json"
    fetch_releases_json > "$RELEASES_JSON" || die "Could not query GitHub Releases for ${REPO}."
    LINE="$(select_release_asset_by_version "$RELEASES_JSON")" || die "Release '${TARGET_VERSION}' with Linux x86_64 tarball not found in ${REPO}."
    IFS=$'\t' read -r LATEST_TAG ASSET_NAME _ _ _ <<< "$LINE"
    LATEST_VER="$(normalize_ver "$LATEST_TAG")"
  else
    CATALOG_JSON="$TMP_DIR/apps.json"
    fetch_catalog_json > "$CATALOG_JSON" || die "Could not fetch catalog from ${CATALOG_URL}."
    LINE="$(parse_catalog_linux_asset "$CATALOG_JSON")" || die "Could not find Linux tarball entry for '${APP_ID}' in ${CATALOG_URL}."
    IFS=$'\t' read -r LATEST_VER ASSET_NAME _ _ _ <<< "$LINE"
  fi
  echo "Latest Linux release: $LATEST_VER ($ASSET_NAME)"
  if [ -n "$OLD_VER" ] && [ "$OLD_VER" = "$LATEST_VER" ]; then
    echo "Status: up to date."
  elif [ -n "$OLD_VER" ]; then
    echo "Status: update available ($OLD_VER -> $LATEST_VER)."
  else
    echo "Status: ready to install."
  fi
  exit 0
fi

TARBALL_PATH=""
ASSET_NAME=""
RESOLVED_VER=""
EXPECTED_SHA=""
ICON_URL=""
SUMS_PATH=""

if [ -n "$LOCAL_FILE" ]; then
  [ -f "$LOCAL_FILE" ] || die "Local archive not found: $LOCAL_FILE"
  TARBALL_PATH="$LOCAL_FILE"
  ASSET_NAME="$(basename "$LOCAL_FILE")"
  RESOLVED_VER="${TARGET_VERSION:-local}"
  echo "==> Installing YtDown ($RESOLVED_VER) from local file: $LOCAL_FILE"
elif [ -n "$TARGET_VERSION" ]; then
  RELEASES_JSON="$TMP_DIR/releases.json"
  echo "==> Looking up release '${TARGET_VERSION}' in ${REPO}..."
  fetch_releases_json > "$RELEASES_JSON" || die "Could not query GitHub Releases for ${REPO}."
  set +e
  LINE="$(select_release_asset_by_version "$RELEASES_JSON")"
  RC=$?
  set -e
  case "$RC" in
    0) ;;
    3) die "Release '${TARGET_VERSION}' exists in ${REPO} but has no Linux x86_64 tarball asset." ;;
    4) die "Release '${TARGET_VERSION}' was not found in ${REPO}." ;;
    *) die "Failed to parse GitHub Releases response." ;;
  esac
  IFS=$'\t' read -r RELEASE_TAG ASSET_NAME ASSET_URL SUMS_NAME SUMS_URL <<< "$LINE"
  RESOLVED_VER="$(normalize_ver "$RELEASE_TAG")"
  if [ -n "$OLD_VER" ]; then
    if [ "$OLD_VER" = "$RESOLVED_VER" ]; then
      echo "==> Reinstalling YtDown ${RESOLVED_VER}..."
    else
      echo "==> Updating YtDown ${OLD_VER} -> ${RESOLVED_VER}..."
    fi
  else
    echo "==> Installing YtDown ${RESOLVED_VER}..."
  fi
  command -v curl >/dev/null 2>&1 || die "'curl' is required."
  echo "==> Downloading ${ASSET_NAME}..."
  curl -fSL -o "$TMP_DIR/$ASSET_NAME" "$ASSET_URL"
  TARBALL_PATH="$TMP_DIR/$ASSET_NAME"
  if [ -n "$SUMS_URL" ] && [ -n "$SUMS_NAME" ]; then
    curl -fSL -o "$TMP_DIR/$SUMS_NAME" "$SUMS_URL" >/dev/null 2>&1 || true
    if [ -f "$TMP_DIR/$SUMS_NAME" ]; then
      SUMS_PATH="$TMP_DIR/$SUMS_NAME"
    fi
  fi
else
  CATALOG_JSON="$TMP_DIR/apps.json"
  echo "==> Checking Kpitan Apps catalog (${CATALOG_URL})..."
  fetch_catalog_json > "$CATALOG_JSON" || die "Could not fetch catalog from ${CATALOG_URL}."
  LINE="$(parse_catalog_linux_asset "$CATALOG_JSON")" || die "Could not find Linux tarball entry for '${APP_ID}' in ${CATALOG_URL}."
  IFS=$'\t' read -r RESOLVED_VER ASSET_NAME ASSET_URL EXPECTED_SHA ICON_URL <<< "$LINE"
  if [ -n "$OLD_VER" ]; then
    if [ "$OLD_VER" = "$RESOLVED_VER" ]; then
      echo "==> Reinstalling YtDown ${RESOLVED_VER}..."
    else
      echo "==> Updating YtDown ${OLD_VER} -> ${RESOLVED_VER}..."
    fi
  else
    echo "==> Installing YtDown ${RESOLVED_VER}..."
  fi
  echo "==> Downloading ${ASSET_NAME}..."
  curl -fSL -o "$TMP_DIR/$ASSET_NAME" "$ASSET_URL"
  TARBALL_PATH="$TMP_DIR/$ASSET_NAME"
fi

if [ -n "$SUMS_PATH" ] && command -v sha256sum >/dev/null 2>&1; then
  EXPECTED_SHA="$(awk -v f="$ASSET_NAME" '$2 == f || $2 == "*"f {print $1; exit}' "$SUMS_PATH")"
fi

if [ -n "$EXPECTED_SHA" ] && command -v sha256sum >/dev/null 2>&1; then
  ACTUAL_SHA="$(sha256sum "$TARBALL_PATH" | awk '{print $1}')"
  if [ "$EXPECTED_SHA" != "$ACTUAL_SHA" ]; then
    die "SHA256 mismatch for ${ASSET_NAME}! expected=${EXPECTED_SHA} actual=${ACTUAL_SHA}"
  fi
  echo "==> SHA256 verified OK."
fi

STAGE_DIR="$TMP_DIR/stage"
mkdir -p "$STAGE_DIR"
tar -xzf "$TARBALL_PATH" -C "$STAGE_DIR"

FOUND_BIN="$(find "$STAGE_DIR" -maxdepth 2 -type f -executable ! -name '*.so*' ! -name '*.sh' | head -n 1 || true)"
[ -n "$FOUND_BIN" ] || die "Could not find executable binary inside ${ASSET_NAME}."
REL_BIN="${FOUND_BIN#$STAGE_DIR/}"

printf '%s\n' "$RESOLVED_VER" > "$STAGE_DIR/.version"

mkdir -p "$(dirname "$INSTALL_DIR")"
if [ -d "$INSTALL_DIR" ]; then
  BACKUP_DIR="${INSTALL_DIR}.bak.$$"
  rm -rf "$BACKUP_DIR"
  mv "$INSTALL_DIR" "$BACKUP_DIR"
fi

if ! mv "$STAGE_DIR" "$INSTALL_DIR"; then
  if [ -n "$BACKUP_DIR" ] && [ -d "$BACKUP_DIR" ]; then
    mv "$BACKUP_DIR" "$INSTALL_DIR" || true
  fi
  die "Failed to move staged files into ${INSTALL_DIR}."
fi

if [ -n "$BACKUP_DIR" ] && [ -d "$BACKUP_DIR" ]; then
  rm -rf "$BACKUP_DIR"
  BACKUP_DIR=""
fi

mkdir -p "$BIN_DIR"
cat > "$BIN_DIR/ytdown" << EOF
#!/usr/bin/env bash
exec "${INSTALL_DIR}/${REL_BIN}" "\$@"
EOF
chmod +x "$BIN_DIR/ytdown"

ICON_VALUE="${APP_DESKTOP_ID}"
ICON_SRC=""
if [ -f "$INSTALL_DIR/ytdown.png" ]; then
  ICON_SRC="$INSTALL_DIR/ytdown.png"
elif [ -f "$INSTALL_DIR/icon.png" ]; then
  ICON_SRC="$INSTALL_DIR/icon.png"
elif [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/../assets/icons/yt-down.png" ]; then
  ICON_SRC="$SCRIPT_DIR/../assets/icons/yt-down.png"
elif [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/src/assets/icon.png" ]; then
  ICON_SRC="$SCRIPT_DIR/src/assets/icon.png"
elif [ -n "$ICON_URL" ] && command -v curl >/dev/null 2>&1; then
  if curl -fsSL -o "$TMP_DIR/ytdown.png" "$ICON_URL" 2>/dev/null; then
    ICON_SRC="$TMP_DIR/ytdown.png"
  fi
fi

if [ -n "$ICON_SRC" ]; then
  mkdir -p "$(dirname "$ICON_FILE")"
  cp "$ICON_SRC" "$ICON_FILE"
  ICON_VALUE="$ICON_FILE"
fi

rm -f "$LEGACY_DESKTOP_FILE" "$LEGACY_ICON_FILE"

mkdir -p "$(dirname "$DESKTOP_FILE")"
cat > "$DESKTOP_FILE" << EOF
[Desktop Entry]
Type=Application
Name=YtDown
Comment=YouTube video and audio downloader
Exec=${BIN_DIR}/ytdown %u
Icon=${ICON_VALUE}
Categories=AudioVideo;Network;
Terminal=false
StartupWMClass=${APP_DESKTOP_ID}
EOF

refresh_desktop_caches

echo "==> Installed YtDown ${RESOLVED_VER} to ${INSTALL_DIR}"
echo "==> Launcher: ${BIN_DIR}/ytdown"
echo "==> Desktop entry: ${DESKTOP_FILE}"
case ":${PATH}:" in
  *":${BIN_DIR}:"*) ;;
  *)
    echo "TIP: Add ${BIN_DIR} to your PATH:"
    echo "  export PATH=\"${BIN_DIR}:\$PATH\""
    ;;
esac
