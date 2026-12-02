"""Jendela utama (MainWindow) untuk aplikasi Rapihin Aja.

Menyatukan fase Welcome dan Active dalam gaya Windows 11 Fluent + Notion Minimalist:
area pemilihan folder adaptif (`CollapsibleDropZoneWidget`), strip progres tipis
(`FluentProgressStrip`), ringkasan dinamis, tab filter pill (`FilterBarWidget`),
persetujuan rename (`RenameBannerWidget`), dan tabel pratinjau (`PreviewTableWidget`).
"""

import copy
from typing import Any

from PyQt6.QtCore import Qt, QThread
from PyQt6.QtGui import QCloseEvent, QIcon
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.models import FilePlanItem
from core.organizer import has_quarantine_items
from core.paths import get_icon_path
from core.safety import validate_target_directory
from ui.widgets import (
    CollapsibleDropZoneWidget,
    EmptyStateWidget,
    FilterBarWidget,
    FluentProgressStrip,
    ModeSwitcherWidget,
    PreviewTableWidget,
    RenameBannerWidget,
    _format_file_size,
    _repolish_widget,
)
from ui.worker import OrganizeWorker, ScanWorker


class MainWindow(QMainWindow):
    """Jendela utama aplikasi Rapihin Aja dengan progresif disclosure Welcome dan Active."""

    MODE_SUBTITLES: dict[str, str] = {
        "guru": (
            "Mode Guru: Pilah otomatis RPP, soal, nilai, dan administrasi sekolah "
            "— aman dibatalkan 1 klik."
        ),
        "umum": (
            "Mode Umum: Rapikan folder berdasarkan jenis file "
            "(Dokumen, Presentasi, Spreadsheet, Media, Arsip) — aman dibatalkan 1 klik."
        ),
    }

    def __init__(self) -> None:
        """Menginisialisasi tata letak antarmuka, sinyal, dan status awal Welcome State."""
        super().__init__()
        self.setWindowTitle("Rapihin Aja")
        self.setMinimumSize(940, 660)

        icon_path = get_icon_path()
        if icon_path:
            self.setWindowIcon(QIcon(icon_path))

        self.current_folder: str = ""
        self.current_mode: str = "guru"
        self.current_items: list[FilePlanItem] = []
        self._last_wasted_space_info: dict[str, Any] = {}
        self._last_organize_summary: dict[str, int] = {}
        self._is_busy: bool = False
        self._is_closing: bool = False
        self._scan_request_id: int = 0
        self._pending_rescan: bool = False
        self.scan_worker: ScanWorker | None = None
        self.organize_worker: OrganizeWorker | None = None

        self._setup_ui()
        self._connect_signals()
        self._apply_mode_theme(self.current_mode)
        self._set_workspace_active(False)

    def _setup_ui(self) -> None:
        """Menyusun komponen visual utama dengan margin lega dan hierarki fokus bersih."""
        central_widget = QWidget(self)
        central_widget.setObjectName("CentralWidget")
        central_widget.setProperty("appMode", "guru")
        self._central_widget = central_widget
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(24, 20, 24, 20)
        main_layout.setSpacing(12)

        # 1. Header Judul Aplikasi + Pemilih Mode di Pojok Kanan Atas
        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 2)
        header_row.setSpacing(12)

        header_layout = QVBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(3)

        self.title_label = QLabel("Rapihin Aja", self)
        self.title_label.setObjectName("AppTitleLabel")

        self.subtitle_label = QLabel(self.MODE_SUBTITLES["guru"], self)
        self.subtitle_label.setObjectName("AppSubtitleLabel")
        self.subtitle_label.setWordWrap(True)

        header_layout.addWidget(self.title_label)
        header_layout.addWidget(self.subtitle_label)

        self.mode_switcher = ModeSwitcherWidget(self)

        header_row.addLayout(header_layout, stretch=1)
        header_row.addWidget(
            self.mode_switcher,
            alignment=Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight,
        )
        main_layout.addLayout(header_row)

        # Spacer Welcome Atas (aktif hanya saat Welcome State)
        self.welcome_top_spacer = QWidget(self)
        self.welcome_top_spacer.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        main_layout.addWidget(self.welcome_top_spacer, stretch=1)

        # 2. Area Drag-and-Drop Adaptif (Hero saat Welcome -> Toolbar Kompak saat Active)
        self.drop_zone = CollapsibleDropZoneWidget(self)
        main_layout.addWidget(self.drop_zone)

        # 3. Strip Progres Tipis (Kontekstual, tersembunyi ketika tidak ada operasi)
        self.progress_strip = FluentProgressStrip(self)
        main_layout.addWidget(self.progress_strip)

        # 4. Kontainer Workspace Aktif (Ringkasan, Filter Tab, Banner Rename, Tabel)
        self.workspace_container = QWidget(self)
        workspace_layout = QVBoxLayout(self.workspace_container)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(10)

        self.summary_card = QFrame(self.workspace_container)
        self.summary_card.setObjectName("SummaryCard")
        summary_layout = QHBoxLayout(self.summary_card)
        summary_layout.setContentsMargins(14, 10, 14, 10)
        summary_layout.setSpacing(8)

        self.summary_info_label = QLabel(
            "Memeriksa isi folder...",
            self.summary_card,
        )
        self.summary_info_label.setObjectName("SummaryInfoLabel")
        self.summary_info_label.setWordWrap(True)
        summary_layout.addWidget(self.summary_info_label, stretch=1)
        workspace_layout.addWidget(self.summary_card)

        self.filter_bar = FilterBarWidget(self.workspace_container)
        workspace_layout.addWidget(self.filter_bar)

        self.rename_banner = RenameBannerWidget(self.workspace_container)
        workspace_layout.addWidget(self.rename_banner)

        self.content_stack = QStackedWidget(self.workspace_container)
        self.preview_table = PreviewTableWidget(self)
        self.empty_state_widget = EmptyStateWidget(self)
        self.content_stack.addWidget(self.preview_table)
        self.content_stack.addWidget(self.empty_state_widget)
        self.content_stack.setCurrentIndex(0)
        workspace_layout.addWidget(self.content_stack, stretch=1)

        main_layout.addWidget(self.workspace_container, stretch=1)

        # Spacer Welcome Bawah (aktif hanya saat Welcome State)
        self.welcome_bottom_spacer = QWidget(self)
        self.welcome_bottom_spacer.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        main_layout.addWidget(self.welcome_bottom_spacer, stretch=2)

        # 5. Footer Tindakan (Hanya 1 Tombol CTA Biru Dominan di Kanan)
        action_layout = QHBoxLayout()
        action_layout.setContentsMargins(0, 2, 0, 0)
        action_layout.setSpacing(10)

        self.refresh_button = QPushButton("Pindai Ulang", self)
        self.refresh_button.setObjectName("SecondaryButton")
        self.refresh_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_button.setEnabled(False)

        self.undo_button = QPushButton("Batalkan Perapian Terakhir (Undo)", self)
        self.undo_button.setObjectName("SecondaryButton")
        self.undo_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.undo_button.setEnabled(True)

        self.empty_quarantine_button = QPushButton("Bersihkan Karantina ke Sampah", self)
        self.empty_quarantine_button.setObjectName("QuarantineButton")
        self.empty_quarantine_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.empty_quarantine_button.setEnabled(False)

        self.organize_button = QPushButton("Rapikan Sekarang", self)
        self.organize_button.setObjectName("PrimaryButton")
        self.organize_button.setProperty("appMode", "guru")
        self.organize_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.organize_button.setEnabled(False)

        action_layout.addWidget(self.refresh_button)
        action_layout.addWidget(self.undo_button)
        action_layout.addWidget(self.empty_quarantine_button)
        action_layout.addStretch(1)
        action_layout.addWidget(self.organize_button)

        main_layout.addLayout(action_layout)

    def _connect_signals(self) -> None:
        """Menghubungkan sinyal dari widget dan tombol ke slot penangan di MainWindow."""
        self.mode_switcher.mode_changed.connect(self._on_mode_changed)
        self.drop_zone.folder_selected.connect(self._on_folder_selected)
        self.filter_bar.filter_changed.connect(self.preview_table.set_filter_mode)
        self.rename_banner.accept_all_clicked.connect(
            lambda: self.preview_table.set_all_renames_approved(True)
        )
        self.rename_banner.reject_all_clicked.connect(
            lambda: self.preview_table.set_all_renames_approved(False)
        )
        self.preview_table.rename_approval_changed.connect(self._sync_rename_banner)
        self.preview_table.selection_changed.connect(self._on_selection_changed)
        self.refresh_button.clicked.connect(self.start_scan)
        self.organize_button.clicked.connect(self.start_organize)
        self.undo_button.clicked.connect(self.start_undo)
        self.empty_quarantine_button.clicked.connect(self.start_empty_quarantine)

    def _set_workspace_active(self, active: bool) -> None:
        """Mengatur transisi antarmuka antara Welcome State dan Active State."""
        self.welcome_top_spacer.setVisible(not active)
        self.welcome_bottom_spacer.setVisible(not active)
        self.workspace_container.setVisible(active)
        self.drop_zone.set_compact(active)

        self.refresh_button.setVisible(active)
        self.empty_quarantine_button.setVisible(active)
        self.organize_button.setVisible(active)
        self.undo_button.setText(
            "Batalkan (Undo)" if active else "Batalkan Perapian Terakhir (Undo)"
        )

    def _on_folder_selected(self, folder_path: str) -> None:
        """Memvalidasi keamanan folder terpilih lalu langsung memindai jika aman."""
        if self._is_closing or self._is_worker_running(self.organize_worker):
            return

        is_safe, warning_message = validate_target_directory(folder_path)
        if not is_safe:
            QMessageBox.warning(self, "Folder Tidak Dapat Dipilih", warning_message)
            self.drop_zone.set_selected_folder_text(self.current_folder)
            return

        self.current_folder = folder_path
        self.drop_zone.set_selected_folder_text(folder_path)
        self._set_workspace_active(True)
        self.refresh_button.setEnabled(True)
        self._refresh_quarantine_button_state()
        self.start_scan()

    def _sync_rename_banner(self) -> None:
        """Menyelaraskan informasi dan visibilitas banner massal usulan nama baru."""
        total, approved = self.preview_table.get_rename_suggestion_counts()
        self.rename_banner.update_counts(total, approved)

    def _on_selection_changed(self) -> None:
        """Memperbarui ringkasan dinamis dan status tombol eksekusi saat centang berubah."""
        self._update_dynamic_summary()
        self._sync_organize_button_state()

    def _update_dynamic_summary(self) -> None:
        """Menyusun teks ringkasan ramah pengguna yang selalu sinkron di seluruh tab."""
        if not self.current_folder:
            return

        summary = self.preview_table.get_selection_summary()
        if summary["total_files"] == 0:
            self.summary_info_label.setText(
                "Tidak ada file di tingkat utama folder ini yang perlu dirapikan."
            )
            return

        if summary["selected_total"] == 0:
            if summary["unchecked_count"] == 0 and summary["manual_check_count"] > 0:
                self.summary_info_label.setText(
                    f"Seluruh {summary['manual_check_count']} file perlu cek manual  •  "
                    "Tidak ada file yang akan dipindahkan."
                )
                return

            parts = [
                "0 file dipilih untuk dirapikan",
                "Centang minimal 1 file untuk melanjutkan",
            ]
            if summary["manual_check_count"] > 0:
                parts.append(f"{summary['manual_check_count']} perlu cek manual")
            self.summary_info_label.setText("  •  ".join(parts))
            return

        parts: list[str] = []
        if summary["selected_ready"] > 0:
            parts.append(f"{summary['selected_ready']} file siap dirapikan")
        if summary["selected_obsolete"] > 0:
            parts.append(f"{summary['selected_obsolete']} installer usang")
        if summary["selected_duplicates"] > 0:
            parts.append(f"{summary['selected_duplicates']} duplikat diamankan")
        if summary["manual_check_count"] > 0:
            parts.append(f"{summary['manual_check_count']} perlu cek manual")
        if summary["unchecked_count"] > 0:
            parts.append(f"{summary['unchecked_count']} dikecualikan")

        selected_wasted_bytes = summary.get("selected_wasted_bytes", 0)
        if isinstance(selected_wasted_bytes, int) and selected_wasted_bytes > 0:
            formatted_size = _format_file_size(selected_wasted_bytes)
            parts.append(f"Potensi hemat ruang: {formatted_size}")

        self.summary_info_label.setText("  •  ".join(parts))

    @staticmethod
    def _is_worker_running(worker: QThread | None) -> bool:
        """Memeriksa status aktif QThread secara aman terhadap objek yang sudah dihapus."""
        if worker is None:
            return False
        try:
            return worker.isRunning()
        except RuntimeError:
            return False

    def _apply_mode_theme(self, mode: str) -> None:
        """Menyelaraskan palet aksen (Biru Fluent Guru / Oranye Terracotta Umum) dan subjudul di seluruh UI."""
        normalized = "umum" if mode == "umum" else "guru"
        self.setUpdatesEnabled(False)
        try:
            self.subtitle_label.setText(self.MODE_SUBTITLES[normalized])
            self._central_widget.setProperty("appMode", normalized)
            self.organize_button.setProperty("appMode", normalized)
            _repolish_widget(self._central_widget)
            _repolish_widget(self.organize_button)

            self.drop_zone.set_accent_mode(normalized)
            self.progress_strip.set_accent_mode(normalized)
            self.filter_bar.set_accent_mode(normalized)
            self.preview_table.set_accent_mode(normalized)
        finally:
            self.setUpdatesEnabled(True)

    def _on_mode_changed(self, mode: str) -> None:
        """Mengganti profil aktif dan memindai ulang otomatis jika sudah ada folder terpilih."""
        if self._is_closing or self._is_worker_running(self.organize_worker) or (
            self._is_busy and not self._is_worker_running(self.scan_worker)
        ):
            self.mode_switcher.set_mode(self.current_mode, emit_signal=False)
            return

        normalized = "umum" if mode == "umum" else "guru"
        self.current_mode = normalized

        if self.current_folder:
            self.preview_table.clear_items()
            self._apply_mode_theme(normalized)
            self.start_scan()
        else:
            self._apply_mode_theme(normalized)

    def _refresh_quarantine_button_state(self) -> None:
        """Mengaktifkan tombol bersihkan karantina hanya jika folder karantina memiliki isi."""
        has_items = (
            bool(self.current_folder)
            and not self._is_busy
            and has_quarantine_items(self.current_folder)
        )
        self.empty_quarantine_button.setEnabled(has_items)

    def _sync_organize_button_state(self) -> None:
        """Menyelaraskan teks penghitung (N) dan status tombol eksekusi lintas semua tab."""
        selected_count = len(self.preview_table.get_selected_items())
        if selected_count > 0:
            self.organize_button.setText(f"Rapikan Sekarang ({selected_count})")
        else:
            self.organize_button.setText("Rapikan Sekarang")

        if self._is_busy:
            self.organize_button.setEnabled(False)
            return
        self.organize_button.setEnabled(selected_count > 0)

    def _set_controls_busy(self, busy: bool) -> None:
        """Mengatur status aktif/nonaktif kontrol selama proses di latar belakang berjalan."""
        self._is_busy = busy
        self.mode_switcher.set_controls_enabled(not busy)
        self.drop_zone.set_controls_enabled(not busy)
        self.refresh_button.setEnabled(not busy and bool(self.current_folder))
        self.undo_button.setEnabled(not busy)
        self._refresh_quarantine_button_state()
        self.filter_bar.set_controls_enabled(not busy)
        self.preview_table.set_interactive_enabled(not busy)
        self.rename_banner.set_buttons_enabled(not busy)
        self._sync_organize_button_state()

    def _reset_stale_scan_view(self) -> None:
        """Membersihkan tampilan hasil lama sebelum pemindaian baru dimulai."""
        self.current_items = []
        self._last_wasted_space_info = {}
        self.preview_table.clear_items()
        self.filter_bar.setVisible(False)
        self.rename_banner.setVisible(False)
        self.content_stack.setCurrentIndex(0)

    def start_scan(self) -> None:
        """Memulai ScanWorker di latar belakang untuk memeriksa folder yang sedang aktif."""
        if self._is_closing or not self.current_folder:
            return
        if self._is_worker_running(self.organize_worker):
            return

        if self._is_worker_running(self.scan_worker):
            self._scan_request_id += 1
            self._pending_rescan = True
            self._reset_stale_scan_view()
            self.summary_info_label.setText("Sedang memeriksa isi folder...")
            self._set_controls_busy(True)
            assert self.scan_worker is not None
            self.scan_worker.requestInterruption()
            return

        if self._is_busy:
            return

        self._scan_request_id += 1
        req_id = self._scan_request_id
        self._pending_rescan = False

        self._reset_stale_scan_view()
        self.summary_info_label.setText("Sedang memeriksa isi folder...")
        self._set_controls_busy(True)
        self.progress_strip.start_progress("Sedang memeriksa isi folder...", 0)

        worker = ScanWorker(
            folder_path=self.current_folder,
            profile=self.current_mode,
            parent=self,
        )
        self.scan_worker = worker
        worker.progress_updated.connect(
            lambda pct, msg, rid=req_id: self._on_scan_progress(rid, pct, msg)
        )
        worker.scan_finished.connect(
            lambda items, info, rid=req_id: self._on_scan_finished(rid, items, info)
        )
        worker.error_occurred.connect(
            lambda err_msg, rid=req_id: self._on_scan_error(rid, err_msg)
        )
        worker.finished.connect(lambda w=worker: self._on_scan_worker_finished(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_scan_worker_finished(self, worker: ScanWorker) -> None:
        """Membersihkan referensi ScanWorker dan menjalankan antrean pindai ulang bila ada."""
        if self.scan_worker is worker:
            self.scan_worker = None
        if (
            self._pending_rescan
            and not self._is_closing
            and not self._is_worker_running(self.organize_worker)
        ):
            self._pending_rescan = False
            self._is_busy = False
            self.start_scan()

    def _on_organize_worker_finished(self, worker: OrganizeWorker) -> None:
        """Membersihkan referensi OrganizeWorker setelah thread benar-benar selesai."""
        if self.organize_worker is worker:
            self.organize_worker = None

    def _on_worker_progress(self, percent: int, message: str) -> None:
        """Memperbarui strip progres kontekstual secara langsung selama worker berjalan."""
        if self._is_closing:
            return
        self.progress_strip.update_progress(percent, message)

    def _on_scan_progress(self, request_id: int, percent: int, message: str) -> None:
        """Memperbarui progres hanya jika masih cocok dengan permintaan pemindaian aktif."""
        if self._is_closing or request_id != self._scan_request_id:
            return
        self._on_worker_progress(percent, message)

    def _on_scan_error(self, request_id: int, error_message: str) -> None:
        """Menangani error ScanWorker hanya jika berasal dari permintaan pemindaian terkini."""
        if self._is_closing or request_id != self._scan_request_id:
            return
        self._on_worker_error(error_message)

    def _on_scan_finished(
        self,
        request_id: int,
        items: list[FilePlanItem],
        wasted_space_info: dict[str, Any],
    ) -> None:
        """Menampilkan hasil pemeriksaan ke tabel pratinjau, tab filter, dan ringkasan dinamis."""
        if self._is_closing or request_id != self._scan_request_id:
            return

        self.progress_strip.finish_progress()
        self.current_items = items
        self._last_wasted_space_info = wasted_space_info or {}

        self.preview_table.populate_items(items)
        filter_counts = self.preview_table.get_filter_counts()
        self.filter_bar.set_active_filter("all", emit_signal=False)
        self.filter_bar.update_counts(
            total=filter_counts["total"],
            rename=filter_counts["rename"],
            duplicate=filter_counts["duplicate"],
            manual=filter_counts["manual"],
            obsolete=filter_counts["obsolete"],
        )
        self.filter_bar.setVisible(bool(items))

        self._sync_rename_banner()
        self._update_dynamic_summary()

        self.content_stack.setCurrentIndex(1 if not items else 0)
        self._set_controls_busy(False)

    def start_organize(self) -> None:
        """Memulai OrganizeWorker untuk merapikan seluruh file tercentang di semua tab."""
        if self._is_closing:
            return
        selected_items = self.preview_table.get_selected_items()
        if not selected_items:
            return
        if (
            self._is_busy
            or self._is_worker_running(self.organize_worker)
            or self._is_worker_running(self.scan_worker)
        ):
            return

        items_snapshot = [copy.copy(item) for item in selected_items]
        planned_duplicates = sum(1 for item in items_snapshot if item.is_duplicate)
        planned_normal = len(items_snapshot) - planned_duplicates
        planned_renamed = sum(
            1
            for item in items_snapshot
            if not item.is_duplicate
            and item.is_rename_approved
            and item.suggested_name
            and item.suggested_name.strip()
        )
        left_untouched = max(0, len(self.current_items) - len(items_snapshot))

        self._last_organize_summary = {
            "planned_normal": planned_normal,
            "planned_duplicates": planned_duplicates,
            "planned_renamed": planned_renamed,
            "left_untouched": left_untouched,
        }

        self._set_controls_busy(True)
        self.progress_strip.start_progress("Sedang merapikan file...", 0)
        worker = OrganizeWorker(
            mode="organize",
            items=items_snapshot,
            base_folder_path=self.current_folder,
            parent=self,
        )
        self.organize_worker = worker
        worker.progress_updated.connect(self._on_worker_progress)
        worker.operation_finished.connect(self._on_organize_finished)
        worker.error_occurred.connect(self._on_worker_error)
        worker.finished.connect(lambda w=worker: self._on_organize_worker_finished(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_organize_finished(self, success_count: int, errors: list[str]) -> None:
        """Menampilkan dialog ringkasan hasil yang menenangkan lalu memeriksa ulang isi folder."""
        if self._is_closing:
            return
        self.progress_strip.finish_progress()
        self._set_controls_busy(False)
        snapshot = self._last_organize_summary
        planned_normal = snapshot.get("planned_normal", success_count)
        planned_duplicates = snapshot.get("planned_duplicates", 0)
        planned_renamed = snapshot.get("planned_renamed", 0)
        left_untouched = snapshot.get("left_untouched", 0)

        if not errors:
            lines = [f"Selesai! Sebanyak {success_count} file telah berhasil diproses:"]
            if planned_normal > 0:
                rename_note = (
                    f" ({planned_renamed} di antaranya diberi nama baru yang lebih rapi)"
                    if planned_renamed > 0
                    else ""
                )
                lines.append(
                    f"• {planned_normal} file dirapikan ke folder kategorinya{rename_note}."
                )
            if planned_duplicates > 0:
                lines.append(
                    f"• {planned_duplicates} file kembar diamankan ke folder '_Karantina_Duplikat'."
                )
            if left_untouched > 0:
                lines.append(
                    f"• {left_untouched} file sengaja dibiarkan tetap di folder asal."
                )
            lines.append(
                "\nJika ingin mengembalikan semuanya seperti semula, Anda dapat menekan "
                "tombol \"Batalkan (Undo)\" kapan saja."
            )
            QMessageBox.information(self, "Folder Berhasil Dirapikan", "\n".join(lines))
        else:
            detail = "\n".join(f"• {note}" for note in errors[:5])
            msg = (
                f"Sebanyak {success_count} file berhasil dirapikan.\n\n"
                f"Beberapa file belum dapat dipindahkan saat ini:\n{detail}\n\n"
                "Pastikan file tersebut tidak sedang dibuka di aplikasi lain, "
                "lalu Anda dapat menekan \"Pindai Ulang\" atau \"Batalkan (Undo)\" kapan saja."
            )
            QMessageBox.warning(self, "Perapian Selesai dengan Catatan", msg)

        if self._is_closing:
            return

        if self.current_folder:
            if self._is_worker_running(self.organize_worker):
                assert self.organize_worker is not None
                self.organize_worker.wait(2000)
            if not self._is_worker_running(self.organize_worker):
                self.organize_worker = None
            self.start_scan()

    def start_undo(self) -> None:
        """Memulai OrganizeWorker dalam mode 'undo' untuk memulihkan transaksi terakhir."""
        if self._is_closing:
            return
        if (
            self._is_busy
            or self._is_worker_running(self.organize_worker)
            or self._is_worker_running(self.scan_worker)
        ):
            return

        self._set_controls_busy(True)
        self.progress_strip.start_progress(
            "Sedang mengembalikan file ke lokasi dan nama aslinya...", 20
        )
        worker = OrganizeWorker(
            mode="undo",
            base_folder_path=self.current_folder,
            parent=self,
        )
        self.organize_worker = worker
        worker.progress_updated.connect(self._on_worker_progress)
        worker.operation_finished.connect(self._on_undo_finished)
        worker.error_occurred.connect(self._on_worker_error)
        worker.finished.connect(lambda w=worker: self._on_organize_worker_finished(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_undo_finished(self, restored_count: int, errors: list[str]) -> None:
        """Menampilkan hasil pembatalan serta mempertahankan pilihan tabel jika restored_count == 0."""
        if self._is_closing:
            return
        self.progress_strip.finish_progress()
        self._set_controls_busy(False)
        if restored_count > 0:
            base_msg = (
                f"Sebanyak {restored_count} file beserta nama aslinya telah berhasil "
                "dikembalikan ke folder semula."
            )
            if errors:
                detail = "\n".join(f"• {note}" for note in errors[:5])
                QMessageBox.information(
                    self,
                    "Pembatalan Selesai",
                    f"{base_msg}\n\nCatatan tambahan:\n{detail}",
                )
            else:
                QMessageBox.information(self, "Pembatalan Berhasil", base_msg)
        else:
            info_text = (
                "\n".join(errors[:5])
                if errors
                else "Belum ada riwayat perapian yang dapat dibatalkan."
            )
            QMessageBox.information(self, "Informasi Pembatalan", info_text)

        if self._is_closing:
            return

        if self._is_worker_running(self.organize_worker):
            assert self.organize_worker is not None
            self.organize_worker.wait(2000)
        if not self._is_worker_running(self.organize_worker):
            self.organize_worker = None

        self._refresh_quarantine_button_state()
        if restored_count > 0 and self.current_folder:
            self.start_scan()

    def start_empty_quarantine(self) -> None:
        """Memindahkan isi folder _Karantina_Duplikat ke Tempat Sampah setelah konfirmasi."""
        if self._is_closing or not self.current_folder:
            return
        if not has_quarantine_items(self.current_folder):
            self._refresh_quarantine_button_state()
            return
        if (
            self._is_busy
            or self._is_worker_running(self.organize_worker)
            or self._is_worker_running(self.scan_worker)
        ):
            return

        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Question)
        dialog.setWindowTitle("Konfirmasi Bersihkan Karantina")
        dialog.setText(
            "Apakah Anda yakin ingin memindahkan seluruh file di dalam folder "
            "'_Karantina_Duplikat' ke Tempat Sampah (Recycle Bin)?"
        )
        dialog.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        dialog.setDefaultButton(QMessageBox.StandardButton.No)

        yes_button = dialog.button(QMessageBox.StandardButton.Yes)
        if yes_button is not None:
            yes_button.setObjectName("DialogPrimaryButton")
            yes_button.setProperty("appMode", self.current_mode)
            _repolish_widget(yes_button)

        no_button = dialog.button(QMessageBox.StandardButton.No)
        if no_button is not None:
            no_button.setObjectName("DialogSecondaryButton")
            _repolish_widget(no_button)

        if dialog.exec() != QMessageBox.StandardButton.Yes or self._is_closing:
            return

        self._set_controls_busy(True)
        self.progress_strip.start_progress(
            "Sedang memindahkan file karantina ke Tempat Sampah...", 20
        )
        worker = OrganizeWorker(
            mode="empty_quarantine",
            base_folder_path=self.current_folder,
            parent=self,
        )
        self.organize_worker = worker
        worker.progress_updated.connect(self._on_worker_progress)
        worker.operation_finished.connect(self._on_empty_quarantine_finished)
        worker.error_occurred.connect(self._on_worker_error)
        worker.finished.connect(lambda w=worker: self._on_organize_worker_finished(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_empty_quarantine_finished(self, trashed_count: int, errors: list[str]) -> None:
        """Menampilkan hasil pembersihan folder karantina ke pengguna."""
        if self._is_closing:
            return
        self.progress_strip.finish_progress()
        self._set_controls_busy(False)
        if trashed_count > 0:
            msg = (
                f"Sebanyak {trashed_count} file dari karantina berhasil dipindahkan "
                "ke Tempat Sampah (Recycle Bin)."
            )
            if errors:
                detail = "\n".join(f"• {note}" for note in errors[:5])
                QMessageBox.warning(
                    self,
                    "Pembersihan Selesai dengan Catatan",
                    f"{msg}\n\nCatatan:\n{detail}",
                )
            else:
                QMessageBox.information(self, "Karantina Dibersihkan", msg)
        else:
            info_text = "\n".join(errors[:5]) if errors else "Folder karantina sudah kosong."
            QMessageBox.information(self, "Informasi Karantina", info_text)

        if not self._is_closing:
            self._refresh_quarantine_button_state()

    def _on_worker_error(self, error_message: str) -> None:
        """Menampilkan pesan ramah pengguna apabila proses di latar belakang mengalami kendala."""
        if self._is_closing:
            return
        self.progress_strip.finish_progress()
        self._set_controls_busy(False)
        if self.current_folder and not self.current_items:
            self.summary_info_label.setText("Pemeriksaan folder belum dapat diselesaikan.")
            self.filter_bar.setVisible(False)
            self.rename_banner.setVisible(False)
            self._sync_organize_button_state()
        self._refresh_quarantine_button_state()
        QMessageBox.warning(self, "Proses Belum Dapat Dilanjutkan", error_message)

    def closeEvent(self, a0: QCloseEvent | None) -> None:  # noqa: N802
        """Menghentikan worker secara kooperatif dan aman sebelum jendela ditutup."""
        self._is_closing = True
        self._pending_rescan = False

        workers: list[tuple[QThread | None, tuple[str, ...]]] = [
            (
                self.scan_worker,
                ("progress_updated", "scan_finished", "error_occurred", "finished"),
            ),
            (
                self.organize_worker,
                ("progress_updated", "operation_finished", "error_occurred", "finished"),
            ),
        ]
        for worker, signal_names in workers:
            if worker is None:
                continue
            for signal_name in signal_names:
                sig = getattr(worker, signal_name, None)
                if sig is not None:
                    try:
                        sig.disconnect()
                    except (TypeError, RuntimeError):
                        pass
            if self._is_worker_running(worker):
                worker.requestInterruption()
                worker.wait(3000)

        if a0 is not None:
            a0.accept()
        super().closeEvent(a0)
