"""Pengujian unit untuk modul core.safety (validate_target_directory).

Memverifikasi pemblokiran direktori sistem operasi kritis dan root pengguna
lintas platform (Linux, macOS, Windows), sekaligus memastikan folder dokumen
biasa seperti Downloads, Documents, dan demo_sandbox tetap diizinkan.
"""

import os
from pathlib import Path, PureWindowsPath
import sys

import pytest

from core.safety import validate_target_directory


def test_blocks_posix_critical_system_directories() -> None:
    """Memastikan direktori kritis sistem Linux dan macOS diblokir termasuk subfoldernya."""
    critical_paths = [
        "/",
        "/bin",
        "/boot",
        "/dev",
        "/etc",
        "/etc/nginx",
        "/lib",
        "/lib64",
        "/proc",
        "/run",
        "/sbin",
        "/sys",
        "/usr",
        "/usr/bin",
        "/usr/local",
        "/var",
        "/System",
        "/System/Library",
        "/Library",
        "/Applications",
        "/private",
    ]
    for path_str in critical_paths:
        is_safe, message = validate_target_directory(path_str)
        assert is_safe is False, f"Seharusnya memblokir: {path_str}"
        assert message != ""


def test_blocks_user_home_root_directories() -> None:
    """Memastikan direktori home utama secara langsung ikut diblokir."""
    home_roots = [
        "~",
        str(Path.home()),
        "/root",
        "/home",
        "/home/guru",
        "/Users",
        "/Users/guru",
    ]
    for path_str in home_roots:
        is_safe, message = validate_target_directory(path_str)
        assert is_safe is False, f"Seharusnya memblokir home root: {path_str}"
        assert message != ""


def test_blocks_windows_critical_and_root_directories() -> None:
    """Memastikan root drive, direktori sistem, dan profil utama Windows diblokir."""
    windows_blocked = [
        r"C:\\",
        r"D:\\",
        "C:",
        r"C:\Windows",
        r"C:\Windows\System32",
        r"C:\Program Files",
        r"C:\Program Files (x86)\App",
        r"C:\ProgramData",
        r"C:\Users",
        r"C:\Users\Guru",
    ]
    for path_str in windows_blocked:
        is_safe, message = validate_target_directory(path_str)
        assert is_safe is False, f"Seharusnya memblokir Windows path: {path_str}"
        assert message != ""


def test_allows_normal_user_subfolders_and_sandbox(tmp_path: Path) -> None:
    """Memastikan folder dokumen biasa, Downloads, dan demo_sandbox tetap diizinkan."""
    allowed_paths = [
        "~/Downloads",
        "/home/guru/Downloads",
        "/Users/guru/Documents",
        r"C:\Users\Guru\Downloads",
        r"C:\Users\Guru\Desktop\Tugas",
        str(tmp_path),
        str(Path(__file__).resolve().parent.parent / "demo_sandbox"),
    ]
    for path_str in allowed_paths:
        is_safe, message = validate_target_directory(path_str)
        assert is_safe is True, f"Seharusnya mengizinkan: {path_str}"
        assert message == ""


def test_empty_path_rejected_with_friendly_message() -> None:
    """Memastikan input kosong ditolak dan seluruh pesan peringatan bebas istilah teknis."""
    forbidden_jargon = ("exception", "traceback", "sha-256", "oserror")

    for empty_val in ("", "   "):
        is_safe, message = validate_target_directory(empty_val)
        assert is_safe is False
        assert message != ""
        assert not any(term in message.lower() for term in forbidden_jargon)

    for sample_blocked in ("/", "/etc", r"C:\Windows", "~"):
        _, message = validate_target_directory(sample_blocked)
        assert not any(term in message.lower() for term in forbidden_jargon)


def test_blocks_traversal_relative_unc_and_sensitive_user_dirs() -> None:
    """Memastikan celah traversal .., path relatif, UNC root, dan folder sensitif user diblokir."""
    blocked_paths = [
        r"C:\Users\Guru\Downloads\..\..\..",
        r"C:\Users\Guru\Downloads\..\..\..\Windows\System32",
        r"C:\Users\Guru\Downloads\..",
        "C:Windows",
        "//server/share",
        r"\\server\share\..",
        r"C:\Users\Guru\AppData",
        r"C:\Users\Guru\AppData\Roaming",
        r"C:\Users\Guru\AppData\Local",
        "/Users/guru/Library",
        "/Users/guru/Library/Application Support",
        "/opt",
        "/opt/rapihin-aja",
        "/home/guru/.ssh",
        "/home/guru/.config",
        "/home/guru/.local/share",
        "/Volumes",
        "/root/.ssh",
        "../etc",
        "relative/folder",
    ]
    for path_str in blocked_paths:
        is_safe, message = validate_target_directory(path_str)
        assert is_safe is False, f"Seharusnya memblokir: {path_str}"
        assert message != ""


def test_macos_private_tmp_and_var_folders_allowed_while_system_private_blocked() -> None:
    """Memastikan /private/tmp dan /private/var/folders diizinkan sedangkan /private sistem diblokir."""
    allowed_private = [
        "/private/tmp",
        "/private/tmp/rapihin_test",
        "/private/var/folders/ab/cd/T/pytest-0/test_1",
    ]
    for path_str in allowed_private:
        is_safe, message = validate_target_directory(path_str)
        assert is_safe is True, f"Seharusnya mengizinkan path temp macOS: {path_str}"
        assert message == ""

    blocked_private = [
        "/private",
        "/private/etc",
        "/private/var",
        "/private/var/db",
        "/private/var/root",
        "/private/var/log",
    ]
    for path_str in blocked_private:
        is_safe, message = validate_target_directory(path_str)
        assert is_safe is False, f"Seharusnya memblokir sistem macOS: {path_str}"
        assert message != ""


def test_blocks_relocated_windows_home_and_symlink_to_system_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memastikan symlink menuju folder sistem diblokir serta home Windows terelokasi ikut dicegah."""
    system_target = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        if os.name == "nt"
        else Path("/etc")
    )
    sys_symlink = tmp_path / "tautan_sistem"
    sys_symlink.symlink_to(system_target, target_is_directory=True)
    is_safe_sym, msg_sym = validate_target_directory(str(sys_symlink))
    assert is_safe_sym is False
    assert msg_sym != ""

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(Path, "home", lambda: PureWindowsPath(r"D:\Profiles\Guru"))

    is_safe_reloc, msg_reloc = validate_target_directory(r"D:\Profiles\Guru")
    assert is_safe_reloc is False
    assert msg_reloc != ""

    is_safe_reloc_case, _ = validate_target_directory("d:\\profiles\\guru\\")
    assert is_safe_reloc_case is False

    is_safe_reloc_appdata, _ = validate_target_directory(r"D:\Profiles\Guru\AppData\Roaming")
    assert is_safe_reloc_appdata is False

    is_safe_win_temp, _ = validate_target_directory(
        r"C:\Users\runneradmin\AppData\Local\Temp\pytest-0\test_1"
    )
    assert is_safe_win_temp is True

    if os.name == "nt":
        monkeypatch.setattr(Path, "home", lambda: Path(r"D:\Profiles\Guru"))
        assert validate_target_directory(r"D:\Profiles\Guru")[0] is False
        assert validate_target_directory(r"D:\Profiles\Guru\AppData\Roaming")[0] is False


def test_macos_apfs_data_volume_unwrapping_and_protection() -> None:
    """Memastikan firmlink APFS macOS /System/Volumes/Data/Users|home dievaluasi akurat."""
    blocked_apfs = [
        "/System/Volumes/Data",
        "/System/Volumes/Data/Library",
        "/System/Volumes/Data/Applications",
        "/System/Volumes/Data/Users",
        "/System/Volumes/Data/Users/guru",
        "/System/Volumes/Data/Users/guru/Library",
        "/System/Volumes/Data/home",
        "/System/Volumes/Data/home/guru",
        "/System/Volumes/Data/home/guru/.ssh",
    ]
    for path_str in blocked_apfs:
        is_safe, message = validate_target_directory(path_str)
        assert is_safe is False, f"Seharusnya memblokir path APFS: {path_str}"
        assert message != ""

    allowed_apfs = [
        "/System/Volumes/Data/Users/guru/Documents",
        "/System/Volumes/Data/home/guru/Downloads",
    ]
    for path_str in allowed_apfs:
        is_safe, message = validate_target_directory(path_str)
        assert is_safe is True, f"Seharusnya mengizinkan subfolder user APFS: {path_str}"
        assert message == ""
