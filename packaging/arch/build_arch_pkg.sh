#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ARCH_DIR="$REPO_ROOT/packaging/arch"
OUT_DIR_ARG="${1:-$REPO_ROOT/dist}"
mkdir -p "$OUT_DIR_ARG"
OUT_DIR="$(cd "$OUT_DIR_ARG" && pwd)"

PKGVER="$(awk -F= '/^pkgver=/{print $2; exit}' "$ARCH_DIR/PKGBUILD")"
if [[ -z "$PKGVER" ]]; then
  echo "Error: Could not read pkgver from $ARCH_DIR/PKGBUILD" >&2
  exit 1
fi

WORK_DIR="$(mktemp -d)"
cleanup() {
  rm -rf "$WORK_DIR"
}
trap cleanup EXIT

TARBALL="$WORK_DIR/cp2pdf-${PKGVER}.tar.gz"
tar -czf "$TARBALL" \
  -C "$REPO_ROOT" \
  --transform="s,^\.,cp2pdf-${PKGVER}," \
  --exclude=".git" \
  --exclude="dist" \
  --exclude="build" \
  --exclude=".venv" \
  --exclude="venv" \
  --exclude="__pycache__" \
  --exclude="*.pyc" \
  --exclude="*.egg-info" \
  --exclude="*.pkg.tar.*" \
  --exclude=".env" \
  .

cp "$ARCH_DIR/PKGBUILD" "$ARCH_DIR/cp2pdf.desktop" "$ARCH_DIR/cp2pdf.svg" "$WORK_DIR/"

MAKEPKG_OPTS=(${MAKEPKG_FLAGS:--f})
(
  cd "$WORK_DIR"
  makepkg "${MAKEPKG_OPTS[@]}"
)

FOUND_PKG=0
for pkg in "$WORK_DIR"/cp2pdf-*.pkg.tar.*; do
  [[ -e "$pkg" ]] || continue
  case "$pkg" in
    *.sig) continue ;;
  esac
  pkg_base="$(basename "$pkg")"
  cp -f "$pkg" "$OUT_DIR/$pkg_base"
  (
    cd "$OUT_DIR"
    sha256sum "$pkg_base" > "${pkg_base}.sha256"
  )
  echo "Built Arch package: $OUT_DIR/$pkg_base"
  echo "SHA256 checksum:    $OUT_DIR/${pkg_base}.sha256"
  FOUND_PKG=1
done

if [[ "$FOUND_PKG" -eq 0 ]]; then
  echo "Error: makepkg did not produce a .pkg.tar.* file in $WORK_DIR" >&2
  exit 1
fi
