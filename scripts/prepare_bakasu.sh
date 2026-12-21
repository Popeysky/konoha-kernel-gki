#!/usr/bin/env bash
set -euo pipefail

KERNEL_DIR="${1:?Kernel directory required}"
VARIANT="${2:?Build variant required}"

BAKASU_URL="https://github.com/Baka-SU/BakaSU.git"
BAKASU_COMMIT="963810b7a14406599ced98b8d64107921b01a951"

SUSFS_URL="https://gitlab.com/simonpunk/susfs4ksu.git"
SUSFS_BRANCH="gki-android15-6.6-dev"
SUSFS_COMMIT="f7387a0e5361a407f8911070ae9705496277d00a"

MODULES_DIR="$KERNEL_DIR/.root_modules"
BAKASU_DIR="$MODULES_DIR/BakaSU"
SUSFS_DIR="$MODULES_DIR/susfs4ksu"

die() {
    echo "[-] $*" >&2
    exit 1
}

ensure_repo() {
    local name="$1"
    local url="$2"
    local dir="$3"
    local branch="$4"
    local commit="$5"
    local remote actual

    if [ -e "$dir" ] && ! git -C "$dir" rev-parse --git-dir >/dev/null 2>&1; then
        die "$name path exists but is not a Git checkout: $dir"
    fi

    if [ ! -e "$dir" ]; then
        mkdir -p "$(dirname "$dir")"
        echo "[+] Cloning $name..."
        git clone --branch "$branch" "$url" "$dir"
    fi

    remote="$(git -C "$dir" remote get-url origin)"
    case "$remote" in
        "$url"|"$url".git) ;;
        *)
            die "$name origin mismatch: $remote"
            ;;
    esac

    actual="$(git -C "$dir" rev-parse HEAD)"

    if [ "$actual" != "$commit" ]; then
        if [ -n "$(git -C "$dir" status --porcelain)" ]; then
            die "$name has local changes at an unexpected commit; refusing reset"
        fi

        echo "[+] Fetching pinned $name commit..."
        git -C "$dir" fetch origin "$branch"

        if ! git -C "$dir" cat-file -e "$commit^{commit}" 2>/dev/null; then
            git -C "$dir" fetch origin "$commit" ||
                die "Cannot fetch pinned $name commit"
        fi

        git -C "$dir" checkout --detach "$commit"
    fi

    actual="$(git -C "$dir" rev-parse HEAD)"
    [ "$actual" = "$commit" ] ||
        die "$name commit verification failed: $actual"

    echo "[+] $name pinned: $actual"
}

[ "$VARIANT" = "susfs" ] ||
    die "BakaSU integration requires variant=susfs"

mkdir -p "$MODULES_DIR"

ensure_repo \
    "BakaSU" "$BAKASU_URL" "$BAKASU_DIR" \
    "main" "$BAKASU_COMMIT"

ensure_repo \
    "SUSFS" "$SUSFS_URL" "$SUSFS_DIR" \
    "$SUSFS_BRANCH" "$SUSFS_COMMIT"

# Inject the pinned SUSFS kernel source.
echo "[+] Injecting pinned SUSFS sources..."

cp "$SUSFS_DIR/kernel_patches/fs/susfs.c" \
   "$KERNEL_DIR/fs/susfs.c"

cp "$SUSFS_DIR/kernel_patches/include/linux/susfs.h" \
   "$KERNEL_DIR/include/linux/susfs.h"

cp "$SUSFS_DIR/kernel_patches/include/linux/susfs_def.h" \
   "$KERNEL_DIR/include/linux/susfs_def.h"

# Add the headers needed by this SUSFS source on this kernel.
python3 - "$KERNEL_DIR/include/linux/susfs_def.h" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
text = path.read_text()

required = [
    "#include <linux/sched.h>",
    "#include <linux/thread_info.h>",
    "#include <linux/cred.h>",
    "#include <asm/current.h>",
]

missing = [line for line in required if line not in text]
if missing:
    anchor = "#include <linux/bits.h>"
    if anchor not in text:
        raise SystemExit(
            "Cannot safely insert SUSFS headers: bits.h anchor missing"
        )

    insertion = anchor + "\n" + "\n".join(missing)
    text = text.replace(anchor, insertion, 1)
    path.write_text(text)
    print("[+] Added SUSFS compatibility headers")
PY

# BakaSU already contains its native SUSFS integration.
# Do NOT apply the generic KernelSU SUSFS patch or legacy fixups.
python3 "$KERNEL_DIR/scripts/remove_open_redirect.py" \
    "$KERNEL_DIR" "$BAKASU_DIR"

# Preserve existing source directories rather than deleting them.
LINK="$KERNEL_DIR/drivers/kernelsu"

if [ -L "$LINK" ]; then
    rm -f "$LINK"
elif [ -e "$LINK" ]; then
    die "$LINK exists and is not a symlink; refusing to delete it"
fi

ln -s "$BAKASU_DIR/kernel" "$LINK"

[ -f "$LINK/Kconfig" ] || die "BakaSU Kconfig missing"
[ -f "$LINK/Kbuild" ] || die "BakaSU Kbuild missing"
[ -e "$BAKASU_DIR/.git" ] || die "BakaSU Git metadata missing"

echo
echo "========== BAKASU INTEGRATION =========="
echo "BakaSU: $(git -C "$BAKASU_DIR" rev-parse HEAD)"
echo "SUSFS:  $(git -C "$SUSFS_DIR" rev-parse HEAD)"
echo "Kernel link: $(readlink -f "$LINK")"
echo "[SUCCESS] BakaSU + SUSFS sources prepared."
