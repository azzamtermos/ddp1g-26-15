"""Pengujian unit untuk modul core.scanner (FolderScanner).

Menguji skenario pemindaian direktori berbasis pathlib.Path:
1. Pengelompokan kategori berdasarkan ekstensi file.
2. Deteksi prioritas kata kunci pada nama file (misal: RPP, Nilai).
3. Pengabaian subfolder dan file tersembunyi (diawali titik) saat memindai.
4. Perilaku fallback aman pada propose_smart_name.
"""

from pathlib import Path
import sys
from xml.sax.saxutils import escape as xml_escape
import zipfile

import pytest

from core.scanner import FolderScanner


def _create_test_pdf(file_path: Path, lines: list[str]) -> None:
    """Membuat file PDF 1.4 valid secara programatik untuk keperluan unit test."""
    if lines:
        ops = ["BT", "/F1 12 Tf", "50 750 Td", "16 TL"]
        for idx, line in enumerate(lines):
            if idx > 0:
                ops.append("T*")
            escaped = (
                line.replace("\\", "\\\\")
                .replace("(", "\\(")
                .replace(")", "\\)")
            )
            ops.append(f"({escaped}) Tj")
        ops.append("ET")
        stream = "\n".join(ops).encode("latin-1")
    else:
        stream = b""

    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        (
            f"5 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1")
            + stream
            + b"\nendstream endobj\n"
        ),
    ]

    buffer = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(buffer))
        buffer.extend(obj)

    xref_offset = len(buffer)
    buffer.extend(
        f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1")
    )
    for off in offsets[1:]:
        buffer.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    buffer.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    file_path.write_bytes(bytes(buffer))


def _create_test_docx(file_path: Path, paragraphs: list[str]) -> None:
    """Membuat file DOCX valid secara programatik untuk keperluan unit test."""
    body_xml = "".join(
        f"<w:p><w:r><w:t>{xml_escape(text)}</w:t></w:r></w:p>"
        for text in paragraphs
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body_xml}</w:body>"
        "</w:document>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    with zipfile.ZipFile(file_path, "w") as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("word/document.xml", document_xml)


def _create_raw_docx(file_path: Path, body_xml: str) -> None:
    """Membuat file DOCX dengan isi `<w:body>` XML mentah untuk menguji edge case XML."""
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document '
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        f"<w:body>{body_xml}</w:body>"
        "</w:document>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    with zipfile.ZipFile(file_path, "w") as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("word/document.xml", document_xml)


def test_determine_category_by_extension(tmp_path: Path) -> None:
    """Menguji penentuan kategori berdasarkan ekstensi file umum."""
    scanner = FolderScanner(rules_path="data/default_rules.json")

    sample_image = tmp_path / "liburan_sekolah.png"
    sample_image.write_bytes(b"fake-png-bytes")

    sample_archive = tmp_path / "kumpulan_tugas.zip"
    sample_archive.write_bytes(b"fake-zip-bytes")

    assert scanner.determine_category(sample_image) == "Foto_dan_Gambar"
    assert scanner.determine_category(sample_archive) == "Paket_File_ZIP"


def test_determine_category_by_keyword_priority(tmp_path: Path) -> None:
    """Menguji deteksi kategori berdasarkan kata kunci spesifik dan word boundary."""
    scanner = FolderScanner(rules_path="data/default_rules.json")

    rpp_file = tmp_path / "RPP_Semester_Ganjil_2026.pdf"
    rpp_file.write_text("Isi dokumen RPP", encoding="utf-8")

    nilai_file = tmp_path / "Rekap_Nilai_Kelas_10A.xlsx"
    nilai_file.write_bytes(b"fake-excel-content")

    soal_file = tmp_path / "Soal_UAS_Matematika.pdf"
    soal_file.write_text("Isi soal UAS", encoding="utf-8")

    desktop_file = tmp_path / "desktop_biasa.pdf"
    desktop_file.write_text("Isi acak tanpa kata kunci", encoding="utf-8")

    generic_pdf = tmp_path / "Document (12).pdf"
    generic_pdf.write_text("Dokumen generik", encoding="utf-8")

    assert scanner.determine_category(rpp_file) == "Materi_dan_Bahan_Ajar"
    assert scanner.determine_category(nilai_file) == "Administrasi_dan_Nilai"
    assert scanner.determine_category(soal_file) == "Soal_dan_Ujian"
    assert scanner.determine_category(desktop_file) == "Lainnya"
    assert scanner.determine_category(generic_pdf) == "Lainnya"


def test_scan_directory_ignores_subfolders_and_hidden_files(tmp_path: Path) -> None:
    """Memastikan scan_directory hanya memindai file tingkat pertama dan mengabaikan subfolder."""
    # Buat file normal di tingkat pertama
    valid_doc = tmp_path / "Materi_Bab_1.pdf"
    valid_doc.write_text("Contoh materi pembelajaran", encoding="utf-8")

    # Buat file tersembunyi (diawali titik) yang harus diabaikan
    hidden_file = tmp_path / ".DS_Store"
    hidden_file.write_text("hidden metadata", encoding="utf-8")

    # Buat subfolder kategori & subfolder karantina yang harus diabaikan
    subfolder = tmp_path / "Materi_dan_Bahan_Ajar"
    subfolder.mkdir()
    (subfolder / "File_Lama.pdf").write_text("Sudah di dalam subfolder", encoding="utf-8")

    quarantine_dir = tmp_path / "_Karantina_Duplikat"
    quarantine_dir.mkdir()
    (quarantine_dir / "Duplikat.pdf").write_text("File karantina", encoding="utf-8")

    progress_records: list[tuple[int, str]] = []
    scanner = FolderScanner(rules_path="data/default_rules.json")
    items = scanner.scan_directory(
        str(tmp_path),
        progress_callback=lambda pct, msg: progress_records.append((pct, msg)),
    )

    assert len(items) == 1
    assert items[0].file_name == "Materi_Bab_1.pdf"
    assert items[0].category == "Materi_dan_Bahan_Ajar"
    assert len(progress_records) == 1
    assert progress_records[-1][0] == 100


def test_propose_smart_name_fallback(tmp_path: Path) -> None:
    """Memastikan propose_smart_name mengembalikan nama file asli sebagai fallback aman."""
    scanner = FolderScanner(rules_path="data/default_rules.json")
    sample_file = tmp_path / "Soal_Ujian_Akhir.docx"
    sample_file.write_text("Isi soal", encoding="utf-8")

    proposed = scanner.propose_smart_name(sample_file, doc_hint=None)
    assert proposed == "Soal_Ujian_Akhir.docx"


def test_determine_category_avoids_keyword_false_positives(tmp_path: Path) -> None:
    """Memastikan tidak ada false positive akibat tumpang tindih atau substring kata kunci."""
    scanner = FolderScanner(rules_path="data/default_rules.json")

    cases = {
        "RPP_Kurikulum_Merdeka.pdf": "Materi_dan_Bahan_Ajar",
        "Soal_Penilaian_Tengah_Semester.pdf": "Soal_dan_Ujian",
        "Materi_Struktur_Atom.pdf": "Materi_dan_Bahan_Ajar",
        "Materi_Fakta_dan_Opini.pdf": "Materi_dan_Bahan_Ajar",
        "Daftar_Nilai_UAS.pdf": "Administrasi_dan_Nilai",
        "Introduction_to_Python.pdf": "Lainnya",
    }

    for filename, expected_category in cases.items():
        file_path = tmp_path / filename
        file_path.write_text("konten uji", encoding="utf-8")
        assert scanner.determine_category(file_path) == expected_category


def test_smart_rename_pdf_with_text_letterhead(tmp_path: Path) -> None:
    """Memastikan PDF generik melewati kop surat teks dan mengekstrak judul utama."""
    scanner = FolderScanner(rules_path="data/default_rules.json")
    pdf_path = tmp_path / "DOC-20261118-WA0004.pdf"
    _create_test_pdf(
        pdf_path,
        [
            "PEMERINTAH KABUPATEN BOGOR",
            "DINAS PENDIDIKAN",
            "Jl. Merdeka No. 10 Telp. (0251) 123456",
            "Nomor: 012/SMAN1/2026",
            "UNDANGAN RAPAT WALI MURID",
        ],
    )

    items = scanner.scan_directory(str(tmp_path))

    assert len(items) == 1
    item = items[0]
    assert item.category == "Administrasi_dan_Nilai"
    assert item.is_skipped is False
    assert item.suggested_name == "Undangan_Rapat_Wali_Murid.pdf"
    assert item.final_name == "Undangan_Rapat_Wali_Murid.pdf"


def test_smart_rename_pdf_with_image_letterhead_rule_a_whitelist(
    tmp_path: Path,
) -> None:
    """Memastikan Aturan A (whitelist judul) menyelamatkan judul pada PDF kop gambar."""
    scanner = FolderScanner(rules_path="data/default_rules.json")
    pdf_path = tmp_path / "CamScanner 11-18-2026.pdf"
    _create_test_pdf(
        pdf_path,
        [
            "SURAT KEPUTUSAN KEPALA SMA NEGERI 1",
            "Tentang Pembagian Tugas Mengajar",
        ],
    )

    items = scanner.scan_directory(str(tmp_path))

    assert len(items) == 1
    item = items[0]
    assert item.category == "Administrasi_dan_Nilai"
    assert item.is_skipped is False
    assert item.suggested_name == "Surat_Keputusan_Kepala_Sma_Negeri_1.pdf"


def test_scan_blank_image_pdf_is_skipped(tmp_path: Path) -> None:
    """Memastikan PDF gambar tanpa teks dibiarkan di tempat asal (is_skipped=True)."""
    scanner = FolderScanner(rules_path="data/default_rules.json")
    pdf_path = tmp_path / "scan_dokumen.pdf"
    _create_test_pdf(pdf_path, [])

    items = scanner.scan_directory(str(tmp_path))

    assert len(items) == 1
    item = items[0]
    assert item.is_skipped is True
    assert item.suggested_name is None
    assert item.proposed_path == str(pdf_path)
    assert item.status_label == "Dibiarkan (Perlu Cek Manual)"


def test_contextual_scan_filename_not_renamed(tmp_path: Path) -> None:
    """Memastikan nama file berkonteks (scan_ktp.pdf) tidak di-rename walau berakhiran scan."""
    scanner = FolderScanner(rules_path="data/default_rules.json")
    pdf_path = tmp_path / "scan_ktp.pdf"
    _create_test_pdf(pdf_path, ["UNDANGAN RAPAT LAIN"])

    items = scanner.scan_directory(str(tmp_path))

    assert len(items) == 1
    item = items[0]
    assert item.category == "Administrasi_dan_Nilai"
    assert item.is_skipped is False
    assert item.suggested_name is None
    assert item.final_name == "scan_ktp.pdf"


def test_smart_rename_generic_docx_via_zipfile_xml(tmp_path: Path) -> None:
    """Memastikan file DOCX generik dibaca via zipfile/xml dan menghasilkan judul & kategori tepat."""
    scanner = FolderScanner(rules_path="data/default_rules.json")
    docx_path = tmp_path / "Document (1).docx"
    _create_test_docx(
        docx_path,
        [
            "PEMERINTAH PROVINSI JAWA BARAT",
            "Jl. Pendidikan No. 5",
            "Modul Ajar Algoritma Pemrograman",
            "Materi untuk kelas X semester ganjil.",
        ],
    )

    items = scanner.scan_directory(str(tmp_path))

    assert len(items) == 1
    item = items[0]
    assert item.category == "Materi_dan_Bahan_Ajar"
    assert item.is_skipped is False
    assert item.suggested_name == "Modul_Ajar_Algoritma_Pemrograman.docx"


def test_general_mode_sorts_by_extension_and_skips_unknown(tmp_path: Path) -> None:
    """Memastikan Mode Umum mengelompokkan file murni menurut tipe/ekstensi ke general_rules.json."""
    files_to_expected = {
        "Soal_Ujian_Matematika.pdf": "Dokumen",
        "catatan_rapat.md": "Dokumen",
        "Paparan_Rapat.pptx": "Presentasi",
        "Data_Anggaran.xlsm": "Spreadsheet",
        "Foto_Liburan.png": "Foto_dan_Gambar",
        "Rekaman_Suara.aac": "Video_dan_Audio",
        "Arsip_Lama.zip": "Paket_File_ZIP",
        "Setup_App.exe": "Installer_Aplikasi",
        "file_aneh.xyz": "Lainnya",
    }
    for name in files_to_expected:
        (tmp_path / name).write_bytes(b"dummy-content")

    scanner = FolderScanner(profile="umum")
    items = scanner.scan_directory(str(tmp_path))
    by_name = {item.file_name: item for item in items}

    for filename, expected_cat in files_to_expected.items():
        assert by_name[filename].category == expected_cat
        if expected_cat == "Lainnya":
            assert by_name[filename].is_skipped is True
        else:
            assert by_name[filename].is_skipped is False


def test_generic_regex_does_not_false_match_indonesian_words(tmp_path: Path) -> None:
    """Memastikan pola WA hanya cocok pada pola WhatsApp, bukan kata seperti Siswa2026 atau Mahasiswa123."""
    scanner = FolderScanner(profile="guru")

    valid_names = ["Siswa2026.pdf", "Mahasiswa123.docx", "Sewa2025.pdf"]
    for name in valid_names:
        file_path = tmp_path / name
        _create_test_pdf(file_path, ["UNDANGAN RAPAT UMUM"]) if name.endswith(".pdf") else _create_test_docx(file_path, ["MODUL AJAR"])
        assert scanner._is_generic_filename(file_path) is False

    generic_names = ["DOC-20261118-WA0004.pdf", "IMG_20261118_WA0012.pdf", "WA0001.pdf"]
    for name in generic_names:
        assert scanner._is_generic_filename(tmp_path / name) is True


def test_guru_mode_reevaluates_category_from_smart_rename(tmp_path: Path) -> None:
    """Memastikan Mode Guru mengevaluasi ulang kategori dari usulan nama baru hasil smart rename."""
    scanner = FolderScanner(profile="guru")
    pdf_path = tmp_path / "DOC-20261118-WA0088.pdf"
    _create_test_pdf(
        pdf_path,
        [
            "PEMERINTAH KOTA DEPOK PROVINSI JAWA BARAT",
            "DINAS PENDIDIKAN WILAYAH DUA",
            "Jl. Margonda Raya Kavling Seratus Dua Puluh Lima Kecamatan Beji",
            "Jl. Nusantara Raya Blok C Komplek Perkantoran Kota Depok Kode Pos 16421",
            "Telp. 021-7750000 Email kontak@contohsekolah.example Website www.contohsekolah.example",
            "Jl. Kartini Raya Nomor Lima Puluh Enam Kelurahan Pancoran Mas Kota Depok",
            "Nomor: 420/088/PAN/2026",
            "Lampiran: Satu Berkas Dokumen Resmi Panitia",
            "SOAL LATIHAN MATEMATIKA",
        ],
    )

    items = scanner.scan_directory(str(tmp_path))

    assert len(items) == 1
    item = items[0]
    assert item.suggested_name == "Soal_Latihan_Matematika.pdf"
    assert item.category == "Soal_dan_Ujian"
    assert item.is_skipped is False


def test_guru_mode_new_extensions_keywords_and_skips_extract_for_non_generic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memastikan ekstensi/kata kunci baru Mode Guru cocok dan ekstraksi tidak dijalankan untuk file non-generik."""
    scanner = FolderScanner(profile="guru")

    (tmp_path / "Rekaman_Suara.aac").write_bytes(b"audio")
    (tmp_path / "Makro_Keuangan.xlsm").write_bytes(b"xlsm")
    (tmp_path / "Laporan_Supervisi_Kelas.pdf").write_bytes(b"pdf")
    (tmp_path / "Lembar_Kerja_Peserta.pdf").write_bytes(b"pdf")
    (tmp_path / "Latihan_Geometri.pdf").write_bytes(b"pdf")
    non_generic_pdf = tmp_path / "Dokumen_Tak_Dikenal.pdf"
    _create_test_pdf(non_generic_pdf, ["SOAL UJIAN AKHIR SEMESTER"])

    extract_calls: list[str] = []
    orig_extract = scanner.extract_document_hint

    def spy_extract(file_path: Path) -> str | None:
        extract_calls.append(file_path.name)
        return orig_extract(file_path)

    monkeypatch.setattr(scanner, "extract_document_hint", spy_extract)

    items = scanner.scan_directory(str(tmp_path))
    by_name = {item.file_name: item for item in items}

    assert by_name["Rekaman_Suara.aac"].category == "Video_dan_Audio"
    assert by_name["Makro_Keuangan.xlsm"].category == "Administrasi_dan_Nilai"
    assert by_name["Laporan_Supervisi_Kelas.pdf"].category == "Administrasi_dan_Nilai"
    assert by_name["Lembar_Kerja_Peserta.pdf"].category == "Materi_dan_Bahan_Ajar"
    assert by_name["Latihan_Geometri.pdf"].category == "Soal_dan_Ujian"
    assert by_name["Dokumen_Tak_Dikenal.pdf"].is_skipped is True
    assert extract_calls == []


def test_scan_ignores_symlinks_office_locks_os_metadata_and_shortcuts(tmp_path: Path) -> None:
    """Memastikan symlink, lock Office (~$*), metadata OS, dan shortcut diabaikan sepenuhnya."""
    scanner = FolderScanner(profile="guru")

    real_file = tmp_path / "RPP_Asli.pdf"
    real_file.write_bytes(b"konten-rpp-asli")

    # Symlink valid dan broken symlink wajib diabaikan
    (tmp_path / "Tautan_RPP.pdf").symlink_to(real_file)
    (tmp_path / "Tautan_Rusak.pdf").symlink_to(tmp_path / "tidak_ada.pdf")

    # File lock MS Office, metadata non-dot OS, dan shortcut OS wajib diabaikan
    ignored_names = [
        "~$Rekap_Nilai.xlsx",
        "~$RPP_Matematika.docx",
        "desktop.ini",
        "Thumbs.db",
        "Rekap_Nilai.lnk",
        "Portal_Sekolah.url",
        "Dapodik.desktop",
        "Portal.webloc",
    ]
    if sys.platform != "win32":
        ignored_names.append("Icon\r")
    for name in ignored_names:
        (tmp_path / name).write_bytes(b"ignored-entry")

    class _FakeIconEntry:
        """Stub entri file untuk menguji pengecualian `Icon\\r` di Windows NTFS secara aman."""

        name = "Icon\r"
        suffix = ""

        @staticmethod
        def is_symlink() -> bool:
            return False

        @staticmethod
        def is_file() -> bool:
            return True

    assert "icon\r" in scanner.ignored_system_files
    assert scanner._should_ignore_entry(_FakeIconEntry()) is True  # type: ignore[arg-type]

    items = scanner.scan_directory(str(tmp_path))

    assert [item.file_name for item in items] == ["RPP_Asli.pdf"]


def test_temp_download_extensions_never_categorized_by_keywords(tmp_path: Path) -> None:
    """Memastikan unduhan sementara (.crdownload/.part/.tmp/.download/.opdownload) tetap is_skipped=True."""
    scanner = FolderScanner(profile="guru")
    scanner_umum = FolderScanner(profile="umum")

    temp_files = [
        "Soal_UTS.pdf.crdownload",
        "Rekap_Nilai.xlsx.part",
        "RPP_Bab1.docx.tmp",
        "Materi_Ajar.download",
        "Video_Kelas.opdownload",
    ]
    for name in temp_files:
        (tmp_path / name).write_bytes(b"sedang-diunduh")

    for active_scanner in (scanner, scanner_umum):
        items = active_scanner.scan_directory(str(tmp_path))
        assert len(items) == len(temp_files)
        for item in items:
            assert item.category == "Lainnya"
            assert item.is_skipped is True
            assert item.suggested_name is None


def test_partial_keywords_word_boundary_prevents_false_positives(tmp_path: Path) -> None:
    """Memastikan pencocokan partial_keywords berbasis batas kata dan mendukung pemisah titik."""
    scanner = FolderScanner(profile="guru")

    expected = {
        "Materi_Pelatihan_Kurikulum_Merdeka.pdf": "Materi_dan_Bahan_Ajar",
        "Pelatihan_Guru_Penggerak.pdf": "Materi_dan_Bahan_Ajar",
        "Materi_Sistem_Peredaran_Darah.pdf": "Materi_dan_Bahan_Ajar",
        "Sistem_Peredaran_Darah.pdf": "Lainnya",
        "Materi_Perulangan_Python.pdf": "Materi_dan_Bahan_Ajar",
        "Perulangan_Python.pdf": "Lainnya",
        "Materi_Getaran_dan_Gelombang.pdf": "Materi_dan_Bahan_Ajar",
        "Getaran_dan_Gelombang.pdf": "Lainnya",
        "Materi_Makna_Tersurat.pdf": "Materi_dan_Bahan_Ajar",
        "Makna_Tersurat.pdf": "Lainnya",
        "Materi_Persoalan_Sosial.pdf": "Materi_dan_Bahan_Ajar",
        "Persoalan_Sosial.pdf": "Lainnya",
        "Pembukuan_Kas_Koperasi.pdf": "Lainnya",
        "Daftar_Material_Renovasi.pdf": "Lainnya",
        "Daftar.Hadir.Siswa.pdf": "Administrasi_dan_Nilai",
    }
    for name in expected:
        (tmp_path / name).write_bytes(b"isi-file")

    items = scanner.scan_directory(str(tmp_path))
    by_name = {item.file_name: item for item in items}

    for name, expected_category in expected.items():
        assert by_name[name].category == expected_category, f"Salah kategori untuk {name}"


def test_docx_xml_handles_br_tab_and_skips_mc_fallback(tmp_path: Path) -> None:
    """Memastikan ekstraksi XML .docx memecah <w:br/>, memberi spasi <w:tab/>, dan melewati <mc:Fallback>."""
    scanner = FolderScanner(profile="guru")
    docx_path = tmp_path / "Document (1).docx"
    _create_raw_docx(
        docx_path,
        (
            "<w:p><w:r>"
            "<w:t>PEMERINTAH KABUPATEN BOGOR</w:t><w:br/>"
            "<w:t>UNDANGAN</w:t><w:tab/><w:t>RAPAT</w:t><w:tab/><w:t>KOMITE</w:t><w:br/>"
            "<w:t>Dengan hormat kami mengundang Bapak Ibu.</w:t>"
            "</w:r></w:p>"
            "<w:p>"
            "<mc:AlternateContent>"
            "<mc:Choice><w:drawing><w:txbxContent>"
            "<w:p><w:r><w:t>Teks Kotak Unik</w:t></w:r></w:p>"
            "</w:txbxContent></w:drawing></mc:Choice>"
            "<mc:Fallback><w:pict><w:txbxContent>"
            "<w:p><w:r><w:t>Teks Kotak Unik</w:t></w:r></w:p>"
            "</w:txbxContent></w:pict></mc:Fallback>"
            "</mc:AlternateContent>"
            "</w:p>"
        ),
    )

    extracted = scanner._extract_docx_text(docx_path)
    lines = extracted.splitlines()
    assert lines[0] == "PEMERINTAH KABUPATEN BOGOR"
    assert lines[1] == "UNDANGAN RAPAT KOMITE"
    assert lines.count("Teks Kotak Unik") == 1

    items = scanner.scan_directory(str(tmp_path))
    assert len(items) == 1
    assert items[0].suggested_name == "Undangan_Rapat_Komite.docx"
    assert items[0].category == "Administrasi_dan_Nilai"


def test_dot_separator_new_teacher_keywords_and_trimmed_false_positives(tmp_path: Path) -> None:
    """Menguji pemisah titik, kata kunci guru baru, serta pencegahan false positive us/un/cp/tp."""
    scanner = FolderScanner(profile="guru")
    expected = {
        "Daftar.Hadir.Siswa.pdf": "Administrasi_dan_Nilai",
        "Lembar.Kerja.IPA.pdf": "Materi_dan_Bahan_Ajar",
        "Kuitansi_Pembayaran_SPP.pdf": "Administrasi_dan_Nilai",
        "Rapot_Semester_1.pdf": "Administrasi_dan_Nilai",
        "Pengumuman_Libur_Sekolah.pdf": "Administrasi_dan_Nilai",
        "Daftar_Siswa_Kelas_10.docx": "Administrasi_dan_Nilai",
        "Laporan_Kegiatan_OSIS.pdf": "Administrasi_dan_Nilai",
        "Ujian_Sekolah_Matematika.pdf": "Soal_dan_Ujian",
        "About_Us.pdf": "Lainnya",
        "UN_Charter_History.pdf": "Lainnya",
        "Manual_Router_TP-Link.pdf": "Lainnya",
        "Daftar_CP_Panitia.pdf": "Lainnya",
    }
    for name in expected:
        (tmp_path / name).write_bytes(b"isi-dummy")

    items = scanner.scan_directory(str(tmp_path))
    by_name = {item.file_name: item for item in items}
    for name, expected_category in expected.items():
        assert by_name[name].category == expected_category, f"Salah kategori untuk {name}"


def test_text_rules_new_generic_letterhead_and_whitelist(tmp_path: Path) -> None:
    """Menguji pola generik baru, filter kop sekolah/salam/email, dan whitelist judul."""
    scanner = FolderScanner(profile="guru")

    generic_names = [
        "Dokumen1.docx",
        "Dokumen (1).docx",
        "New Microsoft Word Document.docx",
        "Untitled document.pdf",
        "Dokumen tanpa judul.pdf",
        "Untitled design.pdf",
        "Desain tanpa judul.pdf",
        "New Doc 2026-11-18 14.30.pdf",
        "Adobe Scan 18 Nov 2026.pdf",
        "Scan (1).pdf",
    ]
    for name in generic_names:
        assert scanner._is_generic_filename(tmp_path / name) is True, f"Harus generik: {name}"

    assert scanner._is_generic_filename(tmp_path / "Dokumen_Tak_Dikenal.pdf") is False
    assert scanner._is_generic_filename(tmp_path / "scan_ktp.pdf") is False

    pdf_path = tmp_path / "Dokumen (1).pdf"
    _create_test_pdf(
        pdf_path,
        [
            "SMAN 1 CONTOH NUSANTARA",
            "tatausaha@contohsekolah.example",
            "Kepada Yth. Bapak Ibu Guru",
            "PENGUMUMAN LIBUR SEMESTER GANJIL",
        ],
    )
    items = scanner.scan_directory(str(tmp_path))
    assert len(items) == 1
    assert items[0].suggested_name == "Pengumuman_Libur_Semester_Ganjil.pdf"
    assert items[0].category == "Administrasi_dan_Nilai"


def test_everyday_extensions_coverage_guru_and_general(tmp_path: Path) -> None:
    """Memastikan seluruh ekstensi harian baru terklasifikasi rapi di Mode Guru dan Mode Umum."""
    common_extensions = {
        ".jfif": "Foto_dan_Gambar",
        ".tif": "Foto_dan_Gambar",
        ".avif": "Foto_dan_Gambar",
        ".heif": "Foto_dan_Gambar",
        ".opus": "Video_dan_Audio",
        ".3gp": "Video_dan_Audio",
        ".wmv": "Video_dan_Audio",
        ".m4v": "Video_dan_Audio",
        ".flv": "Video_dan_Audio",
        ".mpg": "Video_dan_Audio",
        ".mpeg": "Video_dan_Audio",
        ".wma": "Video_dan_Audio",
        ".amr": "Video_dan_Audio",
        ".7z": "Paket_File_ZIP",
        ".rar": "Paket_File_ZIP",
        ".tgz": "Paket_File_ZIP",
        ".msix": "Installer_Aplikasi",
        ".xapk": "Installer_Aplikasi",
    }
    guru_specific = {
        ".epub": "Materi_dan_Bahan_Ajar",
        ".pptm": "Materi_dan_Bahan_Ajar",
        ".ppsx": "Materi_dan_Bahan_Ajar",
        ".xlsb": "Administrasi_dan_Nilai",
        ".xltx": "Administrasi_dan_Nilai",
        ".tsv": "Administrasi_dan_Nilai",
        ".numbers": "Administrasi_dan_Nilai",
    }
    umum_specific = {
        ".epub": "Dokumen",
        ".docm": "Dokumen",
        ".dotx": "Dokumen",
        ".pages": "Dokumen",
        ".pptm": "Presentasi",
        ".ppsx": "Presentasi",
        ".xlsb": "Spreadsheet",
        ".xltx": "Spreadsheet",
        ".tsv": "Spreadsheet",
        ".numbers": "Spreadsheet",
    }

    all_exts = set(common_extensions) | set(guru_specific) | set(umum_specific)
    for ext in all_exts:
        (tmp_path / f"berkas_uji{ext}").write_bytes(b"konten-uji")

    guru_scanner = FolderScanner(profile="guru")
    umum_scanner = FolderScanner(profile="umum")

    for ext, cat in {**common_extensions, **guru_specific}.items():
        assert guru_scanner.determine_category(tmp_path / f"berkas_uji{ext}") == cat, (
            f"Guru gagal pada {ext}"
        )

    for ext, cat in {**common_extensions, **umum_specific}.items():
        assert umum_scanner.determine_category(tmp_path / f"berkas_uji{ext}") == cat, (
            f"Umum gagal pada {ext}"
        )
