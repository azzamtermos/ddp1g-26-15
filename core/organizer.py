"""Modul eksekutor pemindahan file aman, karantina duplikat, dan 1-Click Undo.

Mematuhi aturan keamanan manipulasi file (`safe-file-ops`):
- Seluruh manipulasi path wajib menggunakan `pathlib.Path`.
- Dilarang keras menggunakan `os.remove()`, `os.unlink()`, atau `shutil.rmtree()`.
- File duplikat dipindahkan ke subfolder `_Karantina_Duplikat/` agar 100% Undo-able.
- Pembersihan folder karantina ke Recycle Bin menggunakan `send2trash`.
"""

from collections.abc import Callable
from datetime import datetime
import json
import os
from pathlib import Path
import sys
from typing import Any

from send2trash import send2trash

from core.models import FilePlanItem, TransactionRecord
from core.paths import get_default_undo_log_path, get_user_data_dir


class SafeFileOrganizer:
    """Kelas untuk mengeksekusi rencana perapian file dengan jaminan keamanan dan Undo.

    Attributes:
        undo_log_path: Objek `pathlib.Path` menuju file JSON riwayat transaksi Undo.
    """

    QUARANTINE_FOLDER: str = "_Karantina_Duplikat"
    MAX_UNDO_SESSIONS: int = 20

    def __init__(self, undo_log_path: str | None = None) -> None:
        """Menyiapkan alamat penyimpanan log Undo dan memastikan file JSON tersedia.

        Jika `undo_log_path` tidak ditentukan (`None`), riwayat otomatis disimpan di
        direktori data pengguna (`get_user_data_dir("rapihin-aja")`) agar selalu
        memiliki izin tulis saat aplikasi berjalan dari direktori sistem yang read-only.

        Args:
            undo_log_path: Alamat relatif atau absolut menuju file log transaksi JSON (opsional).
        """
        if undo_log_path is None or not str(undo_log_path).strip():
            self.undo_log_path: Path = get_default_undo_log_path()
        else:
            raw_path = Path(undo_log_path)
            if raw_path.is_absolute():
                self.undo_log_path = raw_path
            elif getattr(sys, "frozen", False):
                self.undo_log_path = get_user_data_dir() / raw_path.name
            else:
                project_root = Path(__file__).resolve().parent.parent
                self.undo_log_path = project_root / raw_path
        self.last_undo_skipped_count: int = 0
        self.last_log_error: str = ""
        self._ensure_undo_log_exists()

    def _ensure_undo_log_exists(self) -> None:
        """Membuat folder penyimpanan dan file `undo_history.json` jika belum ada."""
        try:
            self.undo_log_path.parent.mkdir(parents=True, exist_ok=True)
            if not self.undo_log_path.exists():
                self.undo_log_path.write_text(
                    '{"version": 2, "sessions": []}',
                    encoding="utf-8",
                )
        except OSError as exc:
            self.last_log_error = f"Tidak dapat menyiapkan file riwayat Undo: {exc}"

    def resolve_conflict_path(self, target_path: Path) -> Path:
        """Menghasilkan path tujuan baru dengan penomoran otomatis jika nama file sudah ada.

        Memeriksa `exists() or is_symlink()` agar file maupun broken symlink di tujuan
        tidak pernah tertimpa secara diam-diam.

        Args:
            target_path: Objek `pathlib.Path` tujuan awal yang ingin diperiksa.

        Returns:
            Objek `pathlib.Path` yang dijamin unik dan belum terpakai di folder tujuan.
        """
        if not (target_path.exists() or target_path.is_symlink()):
            return target_path

        parent = target_path.parent
        stem = target_path.stem
        suffix = target_path.suffix
        counter = 1

        while True:
            candidate = parent / f"{stem}_{counter}{suffix}"
            if not (candidate.exists() or candidate.is_symlink()):
                return candidate
            counter += 1

    @staticmethod
    def _sanitize_transactions(raw: Any) -> list[dict[str, str]]:
        """Menyaring dan memvalidasi entri transaksi agar bebas path kosong/tipe rusak."""
        if not isinstance(raw, list):
            return []

        sanitized: list[dict[str, str]] = []
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            old_val = entry.get("old_path")
            new_val = entry.get("new_path")
            if not isinstance(old_val, str) or not isinstance(new_val, str):
                continue
            if not old_val.strip() or not new_val.strip():
                continue
            ts_val = entry.get("timestamp", "")
            timestamp = ts_val if isinstance(ts_val, str) else ""
            sanitized.append(
                {
                    "old_path": old_val,
                    "new_path": new_val,
                    "timestamp": timestamp,
                }
            )
        return sanitized

    @staticmethod
    def _sanitize_created_dirs(raw: Any) -> list[str]:
        """Menyaring daftar direktori baru agar hanya berisi string alamat valid."""
        if not isinstance(raw, list):
            return []
        return [d for d in raw if isinstance(d, str) and d.strip()]

    def _read_undo_sessions(self) -> tuple[list[dict[str, Any]], bool]:
        """Membaca tumpukan sesi Undo secara ketat dengan kompatibilitas format lama."""
        self._ensure_undo_log_exists()
        try:
            raw_content = self.undo_log_path.read_text(encoding="utf-8")
            parsed_data = json.loads(raw_content)
        except (OSError, json.JSONDecodeError):
            return [], False

        if isinstance(parsed_data, dict):
            if "sessions" in parsed_data:
                raw_sessions = parsed_data.get("sessions")
                if not isinstance(raw_sessions, list):
                    return [], False
                sessions: list[dict[str, Any]] = []
                for sess in raw_sessions:
                    if not isinstance(sess, dict):
                        continue
                    tx = self._sanitize_transactions(sess.get("transactions"))
                    dirs = self._sanitize_created_dirs(sess.get("created_dirs"))
                    if tx:
                        sessions.append({"transactions": tx, "created_dirs": dirs})
                return sessions, True

            tx = self._sanitize_transactions(parsed_data.get("transactions"))
            dirs = self._sanitize_created_dirs(parsed_data.get("created_dirs"))
            return ([{"transactions": tx, "created_dirs": dirs}] if tx else []), True

        if isinstance(parsed_data, list):
            tx = self._sanitize_transactions(parsed_data)
            return ([{"transactions": tx, "created_dirs": []}] if tx else []), True

        return [], False

    def _atomic_write_sessions(self, sessions: list[dict[str, Any]]) -> bool:
        """Menulis tumpukan sesi Undo secara atomik melalui file sementara + os.replace."""
        self._ensure_undo_log_exists()
        trimmed = sessions[-self.MAX_UNDO_SESSIONS :]
        payload = {
            "version": 2,
            "sessions": trimmed,
        }
        tmp_path = self.undo_log_path.parent / f".{self.undo_log_path.name}.tmp"
        try:
            self.undo_log_path.parent.mkdir(parents=True, exist_ok=True)
            content = json.dumps(payload, indent=2, ensure_ascii=False)
            tmp_path.write_text(content, encoding="utf-8")
            os.replace(tmp_path, self.undo_log_path)
            self.last_log_error = ""
            return True
        except OSError as exc:
            self.last_log_error = f"Gagal menyimpan riwayat pembatalan (Undo): {exc}"
            return False

    def save_undo_log(
        self,
        transactions: list[dict[str, str]],
        created_dirs: list[str] | None = None,
    ) -> bool:
        """Menambahkan sesi transaksi baru ke tumpukan `undo_history.json` secara atomik.

        Args:
            transactions: Daftar dictionary berisi `old_path`, `new_path`, dan `timestamp`.
            created_dirs: Daftar alamat folder yang baru dibuat saat eksekusi (opsional).

        Returns:
            `True` jika penulisan berhasil, `False` jika gagal menulis ke disk.
        """
        sanitized_tx = self._sanitize_transactions(transactions)
        if not sanitized_tx:
            return True

        sanitized_dirs = self._sanitize_created_dirs(created_dirs or [])
        existing_sessions, parse_ok = self._read_undo_sessions()
        sessions = existing_sessions if parse_ok else []
        sessions.append(
            {
                "transactions": sanitized_tx,
                "created_dirs": sanitized_dirs,
            }
        )
        return self._atomic_write_sessions(sessions)

    def execute_plan(
        self,
        items: list[FilePlanItem],
        progress_callback: Callable[[int, str], None] | None = None,
    ) -> tuple[int, list[str]]:
        """Mengeksekusi pemindahan file ke folder kategori dan karantina duplikat.

        Seluruh perpindahan file (termasuk file duplikat yang masuk ke `_Karantina_Duplikat/`)
        dilakukan dengan `pathlib.Path.rename()` dan dicatat secara aman (`try ... finally`)
        ke tumpukan riwayat Undo secara atomik sehingga 100% dapat dipulihkan.

        Args:
            items: Daftar `FilePlanItem` yang akan dipindahkan.
            progress_callback: Fungsi callback opsional `callback(persen, pesan)`
                untuk memperbarui progres di UI.

        Returns:
            Tuple berisi `(jumlah_berhasil, daftar_pesan_error)`.
        """
        if not items:
            return 0, []

        total_items = len(items)
        success_count = 0
        errors: list[str] = []
        transactions: list[dict[str, str]] = []
        created_dirs: list[str] = []
        timestamp_now = datetime.now().isoformat(timespec="seconds")

        try:
            for index, item in enumerate(items, start=1):
                if item.is_skipped:
                    if progress_callback is not None:
                        percent = int((index / total_items) * 100)
                        progress_callback(
                            percent,
                            f"Melewati file cek manual ({index}/{total_items}): {item.file_name}",
                        )
                    continue

                source_path = Path(item.source_path)
                if not source_path.exists():
                    errors.append(f"File tidak ditemukan: {item.file_name}")
                    if progress_callback is not None:
                        percent = int((index / total_items) * 100)
                        progress_callback(
                            percent,
                            f"Melewati file hilang ({index}/{total_items}): {item.file_name}",
                        )
                    continue

                target_dir = Path(item.proposed_path).parent
                target_name = item.file_name if item.is_duplicate else item.final_name
                desired_target = target_dir / target_name
                dir_was_created = False

                try:
                    if not target_dir.exists():
                        target_dir.mkdir(parents=True, exist_ok=True)
                        dir_was_created = True
                        target_dir_str = str(target_dir)
                        if target_dir_str not in created_dirs:
                            created_dirs.append(target_dir_str)

                    final_target = self.resolve_conflict_path(desired_target)
                    source_path.rename(final_target)

                    record = TransactionRecord(
                        old_path=str(source_path),
                        new_path=str(final_target),
                        timestamp=timestamp_now,
                    )
                    transactions.append(record.to_dict())
                    success_count += 1
                except PermissionError:
                    self._cleanup_failed_empty_dir(target_dir, dir_was_created, created_dirs)
                    errors.append(
                        f"File '{item.file_name}' belum dapat dipindahkan karena sedang dibuka di aplikasi lain."
                    )
                except OSError:
                    self._cleanup_failed_empty_dir(target_dir, dir_was_created, created_dirs)
                    errors.append(
                        f"File '{item.file_name}' tidak dapat dipindahkan saat ini. Pastikan file tidak sedang terbuka atau terkunci."
                    )

                if progress_callback is not None:
                    percent = int((index / total_items) * 100)
                    progress_callback(
                        percent,
                        f"Merapikan file ({index}/{total_items}): {item.file_name}",
                    )
        finally:
            if transactions:
                if not self.save_undo_log(transactions, created_dirs=created_dirs):
                    if self.last_log_error:
                        errors.append(self.last_log_error)

        return success_count, errors

    @staticmethod
    def _cleanup_failed_empty_dir(
        target_dir: Path,
        dir_was_created: bool,
        created_dirs: list[str],
    ) -> None:
        """Menghapus folder baru yang masih kosong jika pemindahan file ke dalamnya gagal."""
        if not dir_was_created:
            return
        try:
            if target_dir.exists() and target_dir.is_dir() and not any(target_dir.iterdir()):
                target_dir.rmdir()
                target_dir_str = str(target_dir)
                if target_dir_str in created_dirs:
                    created_dirs.remove(target_dir_str)
        except OSError:
            pass

    def undo_last_operation(self) -> tuple[int, list[str]]:
        """Mengembalikan file dari sesi transaksi terakhir ke lokasi dan nama aslinya.

        Membaca tumpukan sesi dari `undo_history.json` (mendukung format stack v2,
        objek v1, maupun list lama), memvalidasi path & file target (`is_file() and not is_symlink()`),
        serta mempertahankan riwayat log apabila seluruh file tidak ditemukan (misalnya
        ketika flashdisk/USB sedang dicabut).

        Returns:
            Tuple berisi `(jumlah_dipulihkan, daftar_catatan_atau_error)`.
        """
        self.last_undo_skipped_count = 0
        sessions, parse_ok = self._read_undo_sessions()
        if not parse_ok:
            return 0, ["Catatan pembatalan terakhir tidak dapat dibaca."]

        if not sessions:
            return 0, ["Tidak ada riwayat perapian yang dapat dibatalkan."]

        current_session = sessions[-1]
        earlier_sessions = sessions[:-1]
        transactions: list[dict[str, str]] = current_session["transactions"]
        created_dirs: list[str] = current_session["created_dirs"]

        restored_count = 0
        skipped_count = 0
        skipped_notes: list[str] = []
        errors: list[str] = []
        remaining_transactions: list[dict[str, str]] = []

        for entry in reversed(transactions):
            old_path = Path(entry["old_path"])
            new_path = Path(entry["new_path"])

            if new_path.is_symlink() or not new_path.is_file():
                skipped_count += 1
                skipped_notes.append(
                    f"Melewati '{new_path.name}' karena sudah diubah, dipindah, atau dihapus secara manual."
                )
                continue

            try:
                old_path.parent.mkdir(parents=True, exist_ok=True)
                restore_target = self.resolve_conflict_path(old_path)
                new_path.rename(restore_target)
                restored_count += 1
            except PermissionError:
                errors.append(
                    f"File '{new_path.name}' belum dapat dikembalikan karena sedang dibuka di aplikasi lain."
                )
                remaining_transactions.append(entry)
            except OSError:
                errors.append(
                    f"File '{new_path.name}' tidak dapat dikembalikan saat ini. Pastikan file tidak sedang terbuka atau terkunci."
                )
                remaining_transactions.append(entry)

        # Proteksi USB/drive eksternal dilepas: jangan hapus riwayat jika 0 file ditemukan
        if restored_count == 0 and skipped_count == len(transactions) and not errors:
            self.last_undo_skipped_count = skipped_count
            return 0, [
                "Tidak ada file dari perapian terakhir yang ditemukan. "
                "Jika file berada di flashdisk/USB atau penyimpanan eksternal, pastikan "
                "perangkat sudah terpasang kembali. Riwayat pembatalan (Undo) tetap dipertahankan."
            ]

        # Bersihkan folder yang baru dibuat jika sudah benar-benar kosong (terdalam ke terpendek)
        remaining_dirs: list[str] = []
        for dir_str in sorted(
            created_dirs,
            key=lambda p: (len(Path(p).parts), len(p)),
            reverse=True,
        ):
            dir_path = Path(dir_str)
            try:
                if dir_path.exists() and dir_path.is_dir():
                    if not any(dir_path.iterdir()):
                        dir_path.rmdir()
                    else:
                        remaining_dirs.append(dir_str)
            except OSError:
                remaining_dirs.append(dir_str)

        sessions_to_save = list(earlier_sessions)
        if remaining_transactions:
            sessions_to_save.append(
                {
                    "transactions": list(reversed(remaining_transactions)),
                    "created_dirs": remaining_dirs,
                }
            )

        if not self._atomic_write_sessions(sessions_to_save) and self.last_log_error:
            errors.append(self.last_log_error)

        self.last_undo_skipped_count = skipped_count
        if skipped_count > 0:
            summary_note = (
                f"{skipped_count} file dilewati karena sudah diubah atau dipindahkan "
                "secara manual di luar aplikasi."
            )
            return restored_count, [summary_note, *skipped_notes, *errors]

        return restored_count, errors

    def empty_quarantine_to_trash(self, base_folder_path: str) -> tuple[int, list[str]]:
        """Memindahkan seluruh isi folder `_Karantina_Duplikat/` ke Recycle Bin / Trash OS.

        Mematuhi aturan `safe-file-ops` dengan menggunakan `send2trash` dan tidak pernah
        menghapus file secara permanen (`os.remove` / `shutil.rmtree` dilarang keras).

        Args:
            base_folder_path: Alamat folder utama tempat `_Karantina_Duplikat/` berada.

        Returns:
            Tuple berisi `(jumlah_dibersihkan, daftar_pesan_error)`.
        """
        if not base_folder_path or not str(base_folder_path).strip():
            return 0, ["Folder _Karantina_Duplikat tidak ditemukan atau sudah kosong."]

        quarantine_dir = Path(base_folder_path) / self.QUARANTINE_FOLDER
        if not quarantine_dir.exists() or not quarantine_dir.is_dir():
            return 0, ["Folder _Karantina_Duplikat tidak ditemukan atau sudah kosong."]

        trashed_count = 0
        errors: list[str] = []

        try:
            entries = list(quarantine_dir.iterdir())
        except OSError:
            return 0, ["Folder karantina belum dapat dibuka saat ini."]

        if not entries:
            return 0, ["Folder _Karantina_Duplikat sudah kosong."]

        for entry in entries:
            try:
                send2trash(str(entry))
                trashed_count += 1
            except PermissionError:
                errors.append(
                    f"File '{entry.name}' belum dapat dipindahkan ke Tempat Sampah karena sedang dibuka di aplikasi lain."
                )
            except Exception:  # noqa: BLE001
                errors.append(
                    f"File '{entry.name}' tidak dapat dipindahkan ke Tempat Sampah saat ini."
                )

        return trashed_count, errors


def has_quarantine_items(
    base_folder_path: str,
    quarantine_folder: str = SafeFileOrganizer.QUARANTINE_FOLDER,
) -> bool:
    """Memeriksa secara ringan apakah folder karantina ada dan berisi minimal satu entri.

    Args:
        base_folder_path: Alamat folder utama tempat folder karantina berada.
        quarantine_folder: Nama folder karantina relatif terhadap folder utama.

    Returns:
        `True` jika folder karantina ada dan berisi minimal 1 item, selain itu `False`.
    """
    if not base_folder_path or not str(base_folder_path).strip():
        return False
    quarantine_dir = Path(base_folder_path) / quarantine_folder
    try:
        if not quarantine_dir.exists() or not quarantine_dir.is_dir():
            return False
        return any(quarantine_dir.iterdir())
    except OSError:
        return False


FileOrganizer = SafeFileOrganizer
