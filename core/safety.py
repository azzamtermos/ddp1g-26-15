"""Modul validasi keamanan folder target untuk mencegah modifikasi direktori kritis OS.

Seluruh logika pemeriksaan path (lintas Linux, macOS, dan Windows) ditempatkan
di paket `core/` agar lapisan `ui/` tetap bebas dari impor `os`, `shutil`, atau `pathlib`.
"""

import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import sys

SYSTEM_FOLDER_MSG: str = (
    "Folder ini berisi file penting milik sistem komputer. "
    "Demi keamanan, pilih folder dokumen biasa seperti Downloads atau Dokumen."
)

HOME_OR_DRIVE_MSG: str = (
    "Demi keamanan, jangan rapikan seluruh folder utama pengguna atau drive sekaligus. "
    "Pilih subfolder khusus seperti Downloads, Dokumen, atau folder tugas Anda."
)

_WINDOWS_DRIVE_PREFIX_PATTERN: re.Pattern[str] = re.compile(r"^[a-zA-Z]:")
_WINDOWS_DRIVE_RELATIVE_PATTERN: re.Pattern[str] = re.compile(r"^[a-zA-Z]:(?![\\/]|$)")
_WINDOWS_DRIVE_ONLY_PATTERN: re.Pattern[str] = re.compile(r"^[a-zA-Z]:$")

_WINDOWS_SYSTEM_DIRS: set[str] = {
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "system volume information",
    "$recycle.bin",
    "recovery",
    "perflogs",
}

_WINDOWS_SENSITIVE_HOME_DIRS: set[str] = {
    "appdata",
    ".ssh",
    ".config",
    ".local",
    ".gnupg",
    ".cache",
}

_POSIX_SYSTEM_DIRS: set[str] = {
    "bin",
    "boot",
    "dev",
    "etc",
    "lib",
    "lib64",
    "opt",
    "proc",
    "run",
    "sbin",
    "sys",
    "usr",
    "var",
    "system",
    "library",
    "applications",
}

_POSIX_SENSITIVE_HOME_DIRS: set[str] = {
    "library",
    ".ssh",
    ".config",
    ".local",
    ".gnupg",
    ".cache",
}


def _normalize_windows_path_parts(path_str: str) -> list[str]:
    """Menormalkan path Windows (termasuk prefix `\\\\?\\`) menjadi daftar segmen huruf kecil."""
    cleaned = path_str.strip().replace("/", "\\")
    if cleaned.startswith("\\\\?\\"):
        if cleaned.upper().startswith("\\\\?\\UNC\\"):
            cleaned = "\\\\" + cleaned[8:]
        else:
            cleaned = cleaned[4:]
    normalized = ntpath.normpath(cleaned)
    win_path = PureWindowsPath(normalized)
    return [p.lower().rstrip("\\/") for p in win_path.parts if p.strip()]


def _normalize_posix_parts(path: Path) -> list[str]:
    """Menormalkan segmen path POSIX, termasuk firmlink APFS macOS `/System/Volumes/Data`."""
    parts = [p.lower() for p in path.parts]
    if (
        len(parts) >= 5
        and parts[1:4] == ["system", "volumes", "data"]
        and parts[4] in {"users", "home"}
    ):
        return [parts[0], *parts[4:]]
    return parts


def validate_target_directory(folder_path: str) -> tuple[bool, str]:
    """Memvalidasi apakah alamat folder aman untuk dipindai dan dirapikan.

    Menolak direktori sistem operasi (root `/`, `/etc`, `/usr`, `/opt`, `C:\\Windows`,
    `Program Files`, dsb.), path traversal `..`, symlink menuju folder sistem,
    root drive/UNC (`C:\\`, `//server/share`), folder data sensitif (`AppData`,
    `~/Library`, `~/.ssh`, `~/.config`, `~/.local/share`), serta folder utama
    pengguna langsung (`~`, `/home/<user>`, `C:\\Users\\<user>`, home Windows
    terelokasi) untuk mencegah perapian tidak disengaja pada folder kritis.

    Args:
        folder_path: Alamat folder yang dipilih atau dijatuhkan pengguna.

    Returns:
        Tuple `(is_safe, pesan_peringatan)`. Jika aman, mengembalikan `(True, "")`.
    """
    cleaned = folder_path.strip() if folder_path else ""
    if not cleaned:
        return False, "Silakan pilih folder yang ingin dirapikan terlebih dahulu."

    if sys.platform.startswith("win") and cleaned.startswith("~"):
        try:
            cleaned = str(Path(cleaned).expanduser())
        except OSError:
            return False, "Folder yang dipilih tidak dapat diakses saat ini."

    is_windows_style = (
        bool(_WINDOWS_DRIVE_PREFIX_PATTERN.match(cleaned))
        or cleaned.startswith("\\\\")
        or (cleaned.startswith("//") and not cleaned.startswith("///"))
    )

    # 1. Penanganan path bergaya Windows (lintas platform)
    if is_windows_style:
        if _WINDOWS_DRIVE_RELATIVE_PATTERN.match(cleaned):
            return False, HOME_OR_DRIVE_MSG
        if _WINDOWS_DRIVE_ONLY_PATTERN.match(cleaned):
            return False, HOME_OR_DRIVE_MSG

        normalized = ntpath.normpath(cleaned.replace("/", "\\"))
        if os.name == "nt":
            try:
                normalized = str(Path(normalized).expanduser().resolve())
            except OSError:
                return False, "Folder yang dipilih tidak dapat diakses saat ini."

        parts = _normalize_windows_path_parts(normalized)
        if len(parts) <= 1:
            return False, HOME_OR_DRIVE_MSG

        top_dir = parts[1]
        if top_dir in _WINDOWS_SYSTEM_DIRS:
            return False, SYSTEM_FOLDER_MSG

        if top_dir == "users":
            if len(parts) in (2, 3):
                return False, HOME_OR_DRIVE_MSG
            if len(parts) >= 4 and parts[3] in _WINDOWS_SENSITIVE_HOME_DIRS:
                is_win_temp_subdir = (
                    len(parts) >= 7 and parts[3:6] == ["appdata", "local", "temp"]
                )
                if not is_win_temp_subdir:
                    return False, SYSTEM_FOLDER_MSG

        if sys.platform.startswith("win"):
            try:
                raw_home = Path.home()
                if os.name == "nt" and isinstance(raw_home, Path):
                    try:
                        home_resolved: Path | PureWindowsPath = raw_home.resolve()
                    except OSError:
                        home_resolved = raw_home
                else:
                    home_resolved = raw_home
                home_parts = _normalize_windows_path_parts(str(home_resolved))
                if parts == home_parts:
                    return False, HOME_OR_DRIVE_MSG
                if len(parts) > len(home_parts) and parts[: len(home_parts)] == home_parts:
                    rel_parts = parts[len(home_parts) :]
                    if rel_parts[0] in _WINDOWS_SENSITIVE_HOME_DIRS:
                        is_win_temp_subdir = (
                            len(rel_parts) >= 4
                            and rel_parts[:3] == ["appdata", "local", "temp"]
                        )
                        if not is_win_temp_subdir:
                            return False, SYSTEM_FOLDER_MSG
            except OSError:
                pass

        return True, ""

    # 2. Penanganan path POSIX (Linux / macOS)
    if not cleaned.startswith("/") and not cleaned.startswith("~"):
        return False, HOME_OR_DRIVE_MSG

    try:
        resolved = Path(cleaned).expanduser().resolve()
    except OSError:
        return False, "Folder yang dipilih tidak dapat diakses saat ini."

    parts = _normalize_posix_parts(resolved)
    if len(parts) <= 1:
        return False, SYSTEM_FOLDER_MSG

    top_dir = parts[1]
    if top_dir in _POSIX_SYSTEM_DIRS:
        return False, SYSTEM_FOLDER_MSG

    if top_dir == "private":
        is_private_tmp = len(parts) >= 3 and parts[2] == "tmp"
        is_private_var_folders = (
            len(parts) >= 4 and parts[2] == "var" and parts[3] == "folders"
        )
        if not (is_private_tmp or is_private_var_folders):
            return False, SYSTEM_FOLDER_MSG

    if top_dir == "root":
        return False, HOME_OR_DRIVE_MSG

    if len(parts) == 2 and top_dir in {"home", "users", "volumes"}:
        return False, HOME_OR_DRIVE_MSG

    if len(parts) == 3 and top_dir in {"home", "users"}:
        return False, HOME_OR_DRIVE_MSG

    if top_dir in {"home", "users"} and len(parts) >= 4:
        if parts[3] in _POSIX_SENSITIVE_HOME_DIRS:
            return False, SYSTEM_FOLDER_MSG

    try:
        home_parts = _normalize_posix_parts(Path.home().resolve())
        if parts == home_parts:
            return False, HOME_OR_DRIVE_MSG
        if len(parts) > len(home_parts) and parts[: len(home_parts)] == home_parts:
            if parts[len(home_parts)] in _POSIX_SENSITIVE_HOME_DIRS:
                return False, SYSTEM_FOLDER_MSG
    except OSError:
        pass

    return True, ""
