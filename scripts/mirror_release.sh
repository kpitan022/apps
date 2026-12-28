#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 3 ]]; then
  echo "Uso: $0 <source_repo> <source_tag> <target_tag> [--prerelease] [--pattern GLOB ...]" >&2
  echo "Ejemplo: $0 kpitan022/yt_down v2.1.0 yt-down-v2.1.0 --prerelease" >&2
  exit 1
fi

SOURCE_REPO="$1"
SOURCE_TAG="$2"
TARGET_TAG="$3"
shift 3

PRERELEASE_FLAG=()
PATTERNS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --prerelease)
      PRERELEASE_FLAG+=(--prerelease)
      shift
      ;;
    --pattern)
      PATTERNS+=(-p "$2")
      shift 2
      ;;
    *)
      echo "Flag desconocido: $1" >&2
      exit 1
      ;;
  esac
done

TMPDIR_WORK="$(mktemp -d)"
trap 'rm -rf "$TMPDIR_WORK"' EXIT

echo "Descargando ${SOURCE_REPO}@${SOURCE_TAG}..."
gh release download "$SOURCE_TAG" -R "$SOURCE_REPO" -D "$TMPDIR_WORK" "${PATTERNS[@]}"

if [[ ! -f "$TMPDIR_WORK/SHA256SUMS.txt" ]]; then
  echo "Generando SHA256SUMS.txt..."
  (cd "$TMPDIR_WORK" && sha256sum * > SHA256SUMS.txt)
fi

echo "Publicando release kpitan022/apps@${TARGET_TAG}..."
if gh release view "$TARGET_TAG" -R kpitan022/apps >/dev/null 2>&1; then
  gh release upload "$TARGET_TAG" -R kpitan022/apps --clobber "$TMPDIR_WORK"/*
else
  gh release create "$TARGET_TAG" -R kpitan022/apps \
    "${PRERELEASE_FLAG[@]}" \
    --title "$TARGET_TAG" \
    --notes "Espejado desde ${SOURCE_REPO}@${SOURCE_TAG}." \
    "$TMPDIR_WORK"/*
fi

echo "Listo. Actualizá catalog.yml si cambió la versión/asset y pusheá a main."
