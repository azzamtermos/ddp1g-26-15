"""Pengujian unit untuk modul core.duplicate_finder (DuplicateFinder).

Menguji skenario deteksi file duplikat dan analisis penyimpanan:
1. Perhitungan nilai hash SHA-256 yang konsisten untuk isi file identik.
2. Penandaan file duplikat ke kategori `_Karantina_Duplikat` beserta perubahan status_label.
3. Deteksi file installer/sementara yang sudah usang (melebihi batas hari).
4. Kalkulasi estimasi ruang penyimpanan yang dihemat (`calculate_wasted_space`).
"""

from pathlib import Path

import pytest

from core.duplicate_finder import DuplicateFinder
from core.models import FilePlanItem


def test_calculate_file_hash_identical_and_different(tmp_path: Path) -> None:
    """Memastikan dua file dengan isi sama menghasilkan hash SHA-256 yang identik."""
    finder = DuplicateFinder()

    file_a = tmp_path / "dokumen_asli.pdf"
    file_b = tmp_path / "dokumen_salinan.pdf"
    file_c = tmp_path / "dokumen_berbeda.pdf"

    file_a.write_bytes(b"Konten Pembelajaran DDP1 Identik")
    file_b.write_bytes(b"Konten Pembelajaran DDP1 Identik")
    file_c.write_bytes(b"Konten yang berbeda sama sekali")

    hash_a = finder.calculate_file_hash(file_a)
    hash_b = finder.calculate_file_hash(file_b)
    hash_c = finder.calculate_file_hash(file_c)

    assert hash_a != ""
    assert hash_a == hash_b
    assert hash_a != hash_c


def test_mark_duplicates_routes_second_file_to_quarantine(tmp_path: Path) -> None:
    """Memastikan file kembar kedua ditandai sebagai duplikat dan diarahkan ke _Karantina_Duplikat."""
    finder = DuplicateFinder()

    content = b"Data Modul Praktikum Python"
    original_file = tmp_path / "modul_1.pdf"
    duplicate_file = tmp_path / "modul_1_copy.pdf"
    unique_file = tmp_path / "catatan_lain.txt"

    original_file.write_bytes(content)
    duplicate_file.write_bytes(content)
    unique_file.write_bytes(b"Catatan singkat")

    items = [
        FilePlanItem(
            source_path=str(original_file),
            file_name=original_file.name,
            proposed_name=original_file.name,
            file_size=len(content),
            category="Dokumen_Ajar",
            proposed_path=str(tmp_path / "Dokumen_Ajar" / original_file.name),
        ),
        FilePlanItem(
            source_path=str(duplicate_file),
            file_name=duplicate_file.name,
            proposed_name=duplicate_file.name,
            file_size=len(content),
            category="Dokumen_Ajar",
            proposed_path=str(tmp_path / "Dokumen_Ajar" / duplicate_file.name),
        ),
        FilePlanItem(
            source_path=str(unique_file),
            file_name=unique_file.name,
            proposed_name=unique_file.name,
            file_size=15,
            category="Dokumen_Ajar",
            proposed_path=str(tmp_path / "Dokumen_Ajar" / unique_file.name),
        ),
    ]

    result = finder.mark_duplicates(items)

    assert result[0].is_duplicate is False
    assert result[0].status_label == "Siap Dirapikan"

    assert result[1].is_duplicate is True
    assert result[1].category == "_Karantina_Duplikat"
    assert result[1].status_label == "File Duplikat"
    assert result[1].proposed_path == str(
        tmp_path / "_Karantina_Duplikat" / duplicate_file.name
    )

    assert result[2].is_duplicate is False


def test_detect_obsolete_installers_marks_old_installer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memastikan file installer yang usianya melebihi age_days ditandai sebagai Installer Usang."""
    finder = DuplicateFinder()

    installer_file = tmp_path / "setup_zoom_lama.exe"
    installer_file.write_bytes(b"binary-installer-content")
    file_mtime = installer_file.stat().st_mtime

    # Simulasikan waktu saat ini 45 hari setelah file installer dibuat
    simulated_now = file_mtime + (45 * 86400)
    monkeypatch.setattr("core.duplicate_finder.time.time", lambda: simulated_now)

    item = FilePlanItem(
        source_path=str(installer_file),
        file_name=installer_file.name,
        proposed_name=installer_file.name,
        file_size=24,
        category="Installer_Aplikasi",
        proposed_path=str(tmp_path / "Installer_Aplikasi" / installer_file.name),
    )

    updated = finder.detect_obsolete_installers([item], age_days=30)

    assert updated[0].is_obsolete_temp is True
    assert updated[0].status_label == "Installer Usang"


def test_calculate_wasted_space_summary() -> None:
    """Menguji akurasi perhitungan total byte, jumlah duplikat, dan jumlah installer usang."""
    finder = DuplicateFinder()

    items = [
        FilePlanItem(
            source_path="/dummy/a.pdf",
            file_name="a.pdf",
            proposed_name="a.pdf",
            file_size=1024,
            category="Dokumen_Ajar",
            proposed_path="/dummy/Dokumen_Ajar/a.pdf",
            is_duplicate=False,
            is_obsolete_temp=False,
        ),
        FilePlanItem(
            source_path="/dummy/a_copy.pdf",
            file_name="a_copy.pdf",
            proposed_name="a_copy.pdf",
            file_size=1024,
            category="_Karantina_Duplikat",
            proposed_path="/dummy/_Karantina_Duplikat/a_copy.pdf",
            is_duplicate=True,
            is_obsolete_temp=False,
            status_label="File Duplikat",
        ),
        FilePlanItem(
            source_path="/dummy/old_setup.msi",
            file_name="old_setup.msi",
            proposed_name="old_setup.msi",
            file_size=2048,
            category="Installer_Aplikasi",
            proposed_path="/dummy/Installer_Aplikasi/old_setup.msi",
            is_duplicate=False,
            is_obsolete_temp=True,
            status_label="Installer Usang",
        ),
    ]

    summary = finder.calculate_wasted_space(items)

    assert summary["total_bytes"] == 3072
    assert summary["duplicate_count"] == 1
    assert summary["obsolete_count"] == 1
    assert summary["formatted_size"] == "3.0 KB"


def test_mark_duplicates_prefers_descriptive_name_over_wa_generic(
    tmp_path: Path,
) -> None:
    """Memastikan file bernama deskriptif menang atas file generik WA meskipun urutan list di belakang."""
    finder = DuplicateFinder()
    content = b"Isi RPP Matematika Kelas 10 Identik"

    wa_file = tmp_path / "DOC-20261118-WA0004.pdf"
    rpp_file = tmp_path / "RPP_Matematika_Kelas_10.pdf"
    wa_file.write_bytes(content)
    rpp_file.write_bytes(content)

    items = [
        FilePlanItem(
            source_path=str(wa_file),
            file_name=wa_file.name,
            proposed_name=wa_file.name,
            file_size=len(content),
            category="Lainnya",
            proposed_path=str(tmp_path / "Lainnya" / wa_file.name),
        ),
        FilePlanItem(
            source_path=str(rpp_file),
            file_name=rpp_file.name,
            proposed_name=rpp_file.name,
            file_size=len(content),
            category="Materi_dan_Bahan_Ajar",
            proposed_path=str(tmp_path / "Materi_dan_Bahan_Ajar" / rpp_file.name),
        ),
    ]

    result = finder.mark_duplicates(items)

    assert result[0].is_duplicate is True
    assert result[0].category == "_Karantina_Duplikat"
    assert result[0].status_label == "File Duplikat"
    assert result[0].proposed_path == str(
        tmp_path / "_Karantina_Duplikat" / wa_file.name
    )

    assert result[1].is_duplicate is False
    assert result[1].category == "Materi_dan_Bahan_Ajar"
    assert result[1].status_label == "Siap Dirapikan"


def test_mark_duplicates_prefers_clean_name_over_copy_markers(
    tmp_path: Path,
) -> None:
    """Memastikan nama bersih tanpa penanda salinan menang atas pola (1) dan - Copy."""
    finder = DuplicateFinder()
    content = b"Soal Ujian Akhir Semester Identik"

    numbered_copy = tmp_path / "Soal_UAS (1).pdf"
    named_copy = tmp_path / "Soal_UAS - Copy.pdf"
    clean_file = tmp_path / "Soal_UAS.pdf"

    numbered_copy.write_bytes(content)
    named_copy.write_bytes(content)
    clean_file.write_bytes(content)

    items = [
        FilePlanItem(
            source_path=str(numbered_copy),
            file_name=numbered_copy.name,
            proposed_name=numbered_copy.name,
            file_size=len(content),
            category="Soal_dan_Ujian",
            proposed_path=str(tmp_path / "Soal_dan_Ujian" / numbered_copy.name),
        ),
        FilePlanItem(
            source_path=str(named_copy),
            file_name=named_copy.name,
            proposed_name=named_copy.name,
            file_size=len(content),
            category="Soal_dan_Ujian",
            proposed_path=str(tmp_path / "Soal_dan_Ujian" / named_copy.name),
        ),
        FilePlanItem(
            source_path=str(clean_file),
            file_name=clean_file.name,
            proposed_name=clean_file.name,
            file_size=len(content),
            category="Soal_dan_Ujian",
            proposed_path=str(tmp_path / "Soal_dan_Ujian" / clean_file.name),
        ),
    ]

    result = finder.mark_duplicates(items)

    assert result[0].is_duplicate is True
    assert result[0].category == "_Karantina_Duplikat"
    assert result[1].is_duplicate is True
    assert result[1].category == "_Karantina_Duplikat"
    assert result[2].is_duplicate is False
    assert result[2].status_label == "Siap Dirapikan"


def test_file_plan_item_final_name_behavior() -> None:
    """Memverifikasi nilai default serta perilaku properti FilePlanItem.final_name."""
    base_item = FilePlanItem(
        source_path="/tmp/DOC-20261118-WA0004.pdf",
        file_name="DOC-20261118-WA0004.pdf",
        proposed_name="DOC-20261118-WA0004.pdf",
        file_size=1024,
        category="Lainnya",
        proposed_path="/tmp/Lainnya/DOC-20261118-WA0004.pdf",
    )

    assert base_item.suggested_name is None
    assert base_item.is_rename_approved is True
    assert base_item.is_skipped is False
    assert base_item.final_name == "DOC-20261118-WA0004.pdf"

    base_item.suggested_name = "RPP_Matematika.pdf"
    base_item.is_rename_approved = True
    assert base_item.final_name == "RPP_Matematika.pdf"

    base_item.is_rename_approved = False
    assert base_item.final_name == "DOC-20261118-WA0004.pdf"

    base_item.suggested_name = "   "
    base_item.is_rename_approved = True
    assert base_item.final_name == "DOC-20261118-WA0004.pdf"


def test_mark_duplicates_includes_skipped_manual_check_files(tmp_path: Path) -> None:
    """Memastikan file bertanda Perlu Cek Manual (is_skipped=True) tetap dicek duplikatnya."""
    finder = DuplicateFinder()
    content = b"Konten biner file tak dikenal yang identik"

    file_main = tmp_path / "berkas_tak_dikenal.xyz"
    file_dup = tmp_path / "berkas_tak_dikenal (1).xyz"
    file_main.write_bytes(content)
    file_dup.write_bytes(content)

    items = [
        FilePlanItem(
            source_path=str(file_main),
            file_name=file_main.name,
            proposed_name=file_main.name,
            file_size=len(content),
            category="Lainnya",
            proposed_path=str(file_main),
            is_skipped=True,
            status_label="Dibiarkan (Perlu Cek Manual)",
        ),
        FilePlanItem(
            source_path=str(file_dup),
            file_name=file_dup.name,
            proposed_name=file_dup.name,
            file_size=len(content),
            category="Lainnya",
            proposed_path=str(file_dup),
            is_skipped=True,
            status_label="Dibiarkan (Perlu Cek Manual)",
        ),
    ]

    result = finder.mark_duplicates(items)
    summary = finder.calculate_wasted_space(result)

    assert result[0].is_duplicate is False
    assert result[0].is_skipped is True

    assert result[1].is_duplicate is True
    assert result[1].is_skipped is False
    assert result[1].category == "_Karantina_Duplikat"
    assert result[1].proposed_path == str(
        tmp_path / "_Karantina_Duplikat" / file_dup.name
    )
    assert result[1].status_label == "File Duplikat"
    assert summary["duplicate_count"] == 1
    assert summary["total_bytes"] == len(content)


def test_detect_obsolete_temp_files_unskips_and_routes_to_quarantine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memastikan file sementara usang (.tmp/.crdownload/.part) yang awalnya skipped diarahkan ke karantina."""
    finder = DuplicateFinder()

    old_cr = tmp_path / "unduhan_macet.crdownload"
    old_tmp = tmp_path / "cache_lama.tmp"
    fresh_tmp = tmp_path / "sementara_baru.tmp"
    old_cr.write_bytes(b"partial-data-1")
    old_tmp.write_bytes(b"temp-data-2")
    fresh_tmp.write_bytes(b"fresh-temp")

    base_mtime = fresh_tmp.stat().st_mtime
    simulated_now = base_mtime + (5 * 86400)
    old_mtime = simulated_now - (45 * 86400)

    import os

    os.utime(old_cr, (old_mtime, old_mtime))
    os.utime(old_tmp, (old_mtime, old_mtime))
    monkeypatch.setattr("core.duplicate_finder.time.time", lambda: simulated_now)

    items = [
        FilePlanItem(
            source_path=str(old_cr),
            file_name=old_cr.name,
            proposed_name=old_cr.name,
            file_size=14,
            category="Lainnya",
            proposed_path=str(old_cr),
            is_skipped=True,
            status_label="Dibiarkan (Perlu Cek Manual)",
        ),
        FilePlanItem(
            source_path=str(old_tmp),
            file_name=old_tmp.name,
            proposed_name=old_tmp.name,
            file_size=11,
            category="Lainnya",
            proposed_path=str(old_tmp),
            is_skipped=True,
            status_label="Dibiarkan (Perlu Cek Manual)",
        ),
        FilePlanItem(
            source_path=str(fresh_tmp),
            file_name=fresh_tmp.name,
            proposed_name=fresh_tmp.name,
            file_size=10,
            category="Lainnya",
            proposed_path=str(fresh_tmp),
            is_skipped=True,
            status_label="Dibiarkan (Perlu Cek Manual)",
        ),
    ]

    updated = finder.detect_obsolete_installers(items, age_days=30)
    summary = finder.calculate_wasted_space(updated)

    for idx in (0, 1):
        assert updated[idx].is_obsolete_temp is True
        assert updated[idx].is_skipped is False
        assert updated[idx].category == "_Karantina_Duplikat"
        assert updated[idx].proposed_path == str(
            tmp_path / "_Karantina_Duplikat" / updated[idx].file_name
        )
        assert updated[idx].status_label == "Installer Usang"

    assert updated[2].is_obsolete_temp is False
    assert updated[2].is_skipped is True
    assert updated[2].category == "Lainnya"
    assert summary["obsolete_count"] == 2
    assert summary["total_bytes"] == 25


def test_mark_duplicates_keeps_original_over_cross_os_copy_patterns(tmp_path: Path) -> None:
    """Memastikan file asli Laporan.pdf menang atas pola salinan lintas OS di duplicate_markers."""
    finder = DuplicateFinder()
    content = b"Konten Laporan Tahunan Sekolah Identik"

    copy_names = [
        "Laporan (copy).pdf",
        "Laporan (another copy).pdf",
        "Laporan - Salin.pdf",
        "Laporan - Salin (2).pdf",
        "Laporan_copy_1.pdf",
        "Copy_of_Laporan.pdf",
        "Laporan (salinan).pdf",
        "Salinan_dari_Laporan.pdf",
    ]
    all_names = [*copy_names, "Laporan.pdf"]

    items: list[FilePlanItem] = []
    for name in all_names:
        file_path = tmp_path / name
        file_path.write_bytes(content)
        items.append(
            FilePlanItem(
                source_path=str(file_path),
                file_name=name,
                proposed_name=name,
                file_size=len(content),
                category="Administrasi_dan_Nilai",
                proposed_path=str(tmp_path / "Administrasi_dan_Nilai" / name),
            )
        )

    result = finder.mark_duplicates(items)
    by_name = {item.file_name: item for item in result}

    assert by_name["Laporan.pdf"].is_duplicate is False
    assert by_name["Laporan.pdf"].status_label == "Siap Dirapikan"
    for copy_name in copy_names:
        assert by_name[copy_name].is_duplicate is True, f"Seharusnya duplikat: {copy_name}"
        assert by_name[copy_name].category == "_Karantina_Duplikat"


def test_active_temp_downloads_not_quarantined_by_duplicate_or_obsolete(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memastikan unduhan sementara baru (<30 hari) tetap skipped meski kembar, dan >=30 hari dikarantina."""
    import os

    finder = DuplicateFinder()
    fresh_1 = tmp_path / "unduhan_1.crdownload"
    fresh_2 = tmp_path / "unduhan_2.crdownload"
    old_dl = tmp_path / "lama.part"

    fresh_1.write_bytes(b"same-active-download")
    fresh_2.write_bytes(b"same-active-download")
    old_dl.write_bytes(b"old-partial-download")

    now = fresh_1.stat().st_mtime + (5 * 86400)
    old_mtime = now - (45 * 86400)
    os.utime(old_dl, (old_mtime, old_mtime))
    monkeypatch.setattr("core.duplicate_finder.time.time", lambda: now)

    items = [
        FilePlanItem(
            source_path=str(f),
            file_name=f.name,
            proposed_name=f.name,
            file_size=f.stat().st_size,
            category="Lainnya",
            proposed_path=str(f),
            is_skipped=True,
            status_label="Dibiarkan (Perlu Cek Manual)",
        )
        for f in (fresh_1, fresh_2, old_dl)
    ]

    items = finder.mark_duplicates(items)
    items = finder.detect_obsolete_installers(items, age_days=30)

    assert items[0].is_duplicate is False and items[0].is_obsolete_temp is False and items[0].is_skipped is True
    assert items[1].is_duplicate is False and items[1].is_obsolete_temp is False and items[1].is_skipped is True
    assert items[2].is_obsolete_temp is True
    assert items[2].is_skipped is False
    assert items[2].category == "_Karantina_Duplikat"
