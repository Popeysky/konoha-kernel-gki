#!/usr/bin/env python3
from pathlib import Path
import re
import shutil
import sys

if len(sys.argv) != 3:
    raise SystemExit(
        "Usage: remove_open_redirect.py KERNEL_ROOT BAKASU_ROOT"
    )

ROOT = Path(sys.argv[1]).resolve()
BAKASU = Path(sys.argv[2]).resolve()
MACRO = "CONFIG_KSU_SUSFS_OPEN_REDIRECT"
BACKUP = ROOT / ".git" / "onyx-backups" / "open_redirect"

if not (ROOT / "fs/Kconfig").is_file():
    raise SystemExit("ERROR: invalid kernel source directory")

if not (BAKASU / ".git").exists():
    raise SystemExit("ERROR: BakaSU must be a complete Git checkout")

expected = "963810b7a14406599ced98b8d64107921b01a951"
actual = __import__("subprocess").check_output(
    ["git", "-C", str(BAKASU), "rev-parse", "HEAD"],
    text=True
).strip()

if actual != expected:
    raise SystemExit(
        f"ERROR: BakaSU commit mismatch: {actual}"
    )

def save(path: Path, content: str):
    original = path.read_text()
    if original == content:
        return

    try:
        rel = path.relative_to(ROOT)
        area = "kernel"
    except ValueError:
        rel = path.relative_to(BAKASU)
        area = "bakasu"

    backup = BACKUP / area / rel
    if not backup.exists():
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)

    path.write_text(content)
    print(f"[PATCH] {path}")

def remove_macro_blocks(text: str) -> str:
    # Remove this feature from combined conditions while preserving
    # SUS_MOUNT, SUS_MAP, SUS_PATH and SUS_KSTAT conditions.
    text = re.sub(
        r"\s*\|\|\s*defined\s*\(\s*" + MACRO + r"\s*\)",
        "",
        text
    )
    text = re.sub(
        r"defined\s*\(\s*" + MACRO + r"\s*\)\s*\|\|\s*",
        "",
        text
    )

    lines = text.splitlines(keepends=True)
    result = []
    i = 0

    while i < len(lines):
        line = lines[i]
        match = re.match(
            r"^\s*#\s*(ifdef|if)\b(.*)$", line
        )

        target = False
        if match:
            op, expression = match.groups()
            expression = expression.split("//", 1)[0].strip()

            if op == "ifdef" and expression == MACRO:
                target = True
            elif op == "if" and re.fullmatch(
                r"defined\s*\(?\s*" + MACRO + r"\s*\)?",
                expression
            ):
                target = True

        if not target:
            result.append(line)
            i += 1
            continue

        depth = 0
        j = i
        found_end = False

        while j < len(lines):
            directive = re.match(
                r"^\s*#\s*(if|ifdef|ifndef|endif)\b",
                lines[j]
            )

            if directive:
                kind = directive.group(1)
                if kind in ("if", "ifdef", "ifndef"):
                    depth += 1
                elif kind == "endif":
                    depth -= 1
                    if depth == 0:
                        found_end = True
                        break
            j += 1

        if not found_end:
            raise RuntimeError(
                f"Unbalanced preprocessor block at line {i + 1}"
            )

        print("[REMOVE] Open Redirect conditional block")
        i = j + 1

    return "".join(result)

def remove_kconfig_menu(path: Path):
    lines = path.read_text().splitlines(keepends=True)
    starts = [
        i for i, line in enumerate(lines)
        if line.strip() == 'menu "KernelSU SUSFS"'
    ]

    if not starts:
        return

    if len(starts) != 1:
        raise RuntimeError("Unexpected duplicate SUSFS legacy menus")

    start = starts[0]
    end = next(
        (
            i for i in range(start + 1, len(lines))
            if lines[i].strip() == "endmenu"
        ),
        None
    )

    if end is None:
        raise RuntimeError("Legacy SUSFS menu has no matching endmenu")

    del lines[start:end + 1]
    save(path, "".join(lines))

def remove_kconfig_option(path: Path):
    lines = path.read_text().splitlines(keepends=True)

    # Kconfig uses KSU_..., while .config uses CONFIG_KSU_...
    symbol = MACRO.removeprefix("CONFIG_")
    target = f"config {symbol}"

    starts = [
        i for i, line in enumerate(lines)
        if line.strip() == target
    ]

    if not starts:
        print(f"[OK] Kconfig option already absent: {symbol}")
        return

    if len(starts) != 1:
        raise RuntimeError(
            f"Unexpected duplicate Kconfig options: {symbol}"
        )

    start = starts[0]

    # Remove this option and all its properties/help text,
    # stopping immediately before the next Kconfig symbol.
    end = next(
        (
            i for i in range(start + 1, len(lines))
            if re.match(r"^\s*config\s+\S+", lines[i])
        ),
        len(lines)
    )

    del lines[start:end]
    save(path, "".join(lines))
    print(f"[REMOVE] Kconfig option: {symbol}")

def remove_define(lines, name):
    result = []
    i = 0

    while i < len(lines):
        if re.match(
            r"^\s*#\s*define\s+" + re.escape(name) + r"\b",
            lines[i]
        ):
            while i < len(lines):
                continued = lines[i].rstrip().endswith("\\")
                i += 1
                if not continued:
                    break
            continue

        result.append(lines[i])
        i += 1

    return result

def remove_header_definitions(path: Path):
    lines = path.read_text().splitlines(keepends=True)

    for name in (
        "CMD_SUSFS_ADD_OPEN_REDIRECT",
        "AS_FLAGS_OPEN_REDIRECT",
        "SUSFS_IS_INODE_OPEN_REDIRECT_WITHOUT_UID_CHECK",
        "SUSFS_IS_INODE_OPEN_REDIRECT",
    ):
        lines = remove_define(lines, name)

    save(path, "".join(lines))

def patch_source(path: Path):
    text = path.read_text()
    text = remove_macro_blocks(text)
    text = text.replace("/* open_redirect */", "")
    save(path, text)

kernel_files = [
    "fs/susfs.c",
    "fs/susfs_ksu_compat.c",
    "fs/open.c",
    "fs/namei.c",
    "fs/statfs.c",
    "fs/proc/fd.c",
    "fs/proc/base.c",
    "fs/proc/task_mmu.c",
    "include/linux/susfs.h",
]

bakasu_files = [
    "kernel/supercall/dispatch.c",
]

for rel in kernel_files:
    patch_source(ROOT / rel)

for rel in bakasu_files:
    patch_source(BAKASU / rel)

remove_kconfig_menu(ROOT / "fs/Kconfig")
remove_kconfig_option(BAKASU / "kernel/Kconfig")
remove_header_definitions(ROOT / "include/linux/susfs_def.h")

# Prevent ksud from automatically applying saved Open Redirect entries
# during boot. The kernel command itself is removed by this patch.
init_event = (
    BAKASU / "userspace/ksud/src/android/susfs/init_event.rs"
)
if init_event.is_file():
    text = init_event.read_text()
    text = re.sub(
        r"^[ \t]*handle_result\("
        r"config\.apply_open_redirect\(\),[ \t]*"
        r'"open_redirect"\);[ \t]*\n',
        "",
        text,
        flags=re.MULTILINE
    )
    save(init_event, text)

# Validate that no kernel-side Open Redirect implementation or
# configuration references remain in the patched source files.
scan_files = (
    [ROOT / p for p in kernel_files]
    + [
        ROOT / "fs/Kconfig",
        ROOT / "include/linux/susfs_def.h",
        BAKASU / "kernel/Kconfig",
        BAKASU / "kernel/supercall/dispatch.c",
    ]
)

pattern = re.compile(
    r"CONFIG_KSU_SUSFS_OPEN_REDIRECT|"
    r"CMD_SUSFS_ADD_OPEN_REDIRECT|"
    r"AS_FLAGS_OPEN_REDIRECT|"
    r"SUSFS_IS_INODE_OPEN_REDIRECT|"
    r"susfs_[A-Za-z0-9_]*open_redirect",
    re.IGNORECASE
)

remaining = []
for path in scan_files:
    if path.exists():
        for number, line in enumerate(
            path.read_text().splitlines(), 1
        ):
            if pattern.search(line):
                remaining.append(f"{path}:{number}: {line.strip()}")

if remaining:
    print("\nERROR: Open Redirect references remain:")
    print("\n".join(remaining))
    raise SystemExit(2)

print("\n[SUCCESS] Kernel Open Redirect removal validated.")
print(f"[BACKUP] {BACKUP}")
