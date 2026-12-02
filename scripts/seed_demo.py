"""Skrip pembuat folder simulasi (demo_sandbox/) untuk pengujian Smart File Organizer.

Membuat 32 file dummy realistis dan 2 subfolder terlindungi untuk mendemonstrasikan
seluruh skenario v0.4.0 secara menyeluruh:
- Kontras Mode Guru (7 kategori sekolah) vs Mode Umum (berbasis tipe/ekstensi).
- Offline Smart Rename (.pdf & .docx), termasuk kop surat panjang (>400 karakter)
  yang mengevaluasi ulang kategori hasil rename, serta perlindungan nama valid
  (anti-false-positive pola WA pada Siswa2026 / Mahasiswa123).
- Grup duplikat 2-arah & 3-arah (SHA-256 + skor kualitas nama), termasuk duplikat
  pada file berkategori Perlu Cek Manual.
- File installer & file sementara usang (.exe, .crdownload, .tmp) vs baru.
"""

import os
from pathlib import Path
import random
import shutil
import time
from xml.sax.saxutils import escape as xml_escape
import zipfile


def _build_pdf_bytes(lines: list[str]) -> bytes:
    """Membangun byte file PDF 1.4 valid menggunakan font standar /Helvetica."""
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
    return bytes(buffer)


def _write_docx(file_path: Path, paragraphs: list[str]) -> None:
    """Membuat file .docx valid menggunakan modul standar zipfile dan XML."""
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


def seed_demo_sandbox() -> Path:
    """Mereset dan mengisi `demo_sandbox/` dengan skenario uji kompleks v0.4.0."""
    project_root = Path(__file__).resolve().parent.parent
    sandbox_dir = project_root / "demo_sandbox"

    if (
        sandbox_dir.exists()
        and sandbox_dir.name == "demo_sandbox"
        and sandbox_dir.parent == project_root
    ):
        shutil.rmtree(sandbox_dir)

    sandbox_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(202604)

    # 1. Smart Rename PDF dengan Kop Surat Teks -> target Soal_dan_Ujian/ (Guru) | Dokumen/ (Umum)
    (sandbox_dir / "DOC-20261118-WA0004.pdf").write_bytes(
        _build_pdf_bytes(
            [
                "PEMERINTAH PROVINSI DKI JAKARTA",
                "DINAS PENDIDIKAN",
                "Jl. Raya Jagakarsa No. 10, Telp 021-123456",
                "SOAL PENILAIAN TENGAH SEMESTER GANJIL",
            ]
        )
    )

    # 2. Smart Rename PDF Kop Panjang (>400 karakter sebelum judul) -> uji re-evaluasi kategori Mode Guru
    (sandbox_dir / "DOC-20261120-WA0077.pdf").write_bytes(
        _build_pdf_bytes(
            [
                "PEMERINTAH KOTA DEPOK PROVINSI JAWA BARAT",
                "DINAS PENDIDIKAN WILAYAH DUA",
                "Jl. Margonda Raya Kavling Seratus Dua Puluh Lima Kecamatan Beji",
                "Jl. Nusantara Raya Blok C Komplek Perkantoran Kota Depok Kode Pos 16421",
                "Telp. 021-7750000 Email kontak@contohsekolah.example Website www.contohsekolah.example",
                "Jl. Kartini Raya Nomor Lima Puluh Enam Kelurahan Pancoran Mas Kota Depok",
                "Nomor: 420/088/PAN/2026",
                "Lampiran: Satu Berkas Dokumen Resmi Panitia",
                "SOAL LATIHAN MATEMATIKA WAJIB",
            ]
        )
    )

    # 3. Smart Rename PDF dengan Kop Gambar (Aturan A Whitelist) -> target Administrasi_dan_Nilai/
    (sandbox_dir / "CamScanner_20261119_0815.pdf").write_bytes(
        _build_pdf_bytes(
            [
                "SURAT KEPUTUSAN KEPALA SMA NEGERI 1",
                "Tentang Pembagian Tugas Guru Semester Ganjil",
            ]
        )
    )

    # 4. Smart Rename DOCX #1 (zipfile + XML) -> target Materi_dan_Bahan_Ajar/
    _write_docx(
        sandbox_dir / "Document (1).docx",
        [
            "MODUL AJAR MATEMATIKA KELAS X",
            "Materi Pembelajaran Semester Ganjil Kurikulum Merdeka",
        ],
    )

    # 5. Smart Rename DOCX #2 (kop surat + kata kunci baru 'supervisi') -> Administrasi_dan_Nilai/
    _write_docx(
        sandbox_dir / "Untitled 2.docx",
        [
            "PEMERINTAH KABUPATEN BOGOR",
            "Jl. Pendidikan No. 12 Telp. 0251-888123",
            "Nomor: 008/SMAN1/2026",
            "JADWAL SUPERVISI AKADEMIK GURU",
            "Semester Genap Tahun Ajaran 2026/2027",
        ],
    )

    # 6. Safe-Skip / Cek Manual (PDF scan kosong & ekstensi tak dikenal)
    (sandbox_dir / "scan_dokumen.pdf").write_bytes(_build_pdf_bytes([]))
    (sandbox_dir / "backup_database_sekolah.bak").write_bytes(
        b"BAK\x00Database Cadangan Sekolah\n"
        + bytes(rng.getrandbits(8) for _ in range(3072))
    )

    # 7. Perlindungan Anti-False-Positive (dilarang di-rename walau mirip pola scan/WA)
    (sandbox_dir / "scan_ktp.pdf").write_bytes(
        _build_pdf_bytes(["KARTU TANDA PENDUDUK"])
    )
    (sandbox_dir / "Siswa2026_Daftar_Hadir.pdf").write_bytes(
        _build_pdf_bytes(["DAFTAR HADIR SISWA TAHUN 2026"])
    )
    (sandbox_dir / "Mahasiswa123_Catatan_Seminar.pdf").write_bytes(
        _build_pdf_bytes(["CATATAN SEMINAR AKADEMIK"])
    )

    # 8. Kontras Mode Guru vs Mode Umum (kata kunci guru & ekstensi baru v0.4.0)
    _write_docx(
        sandbox_dir / "Lembar_Kerja_Fisika_Bab3.docx",
        ["LEMBAR KERJA PESERTA DIDIK FISIKA BAB 3", "Hukum Newton dan Aplikasinya"],
    )
    (sandbox_dir / "Proposal_Workshop_Kurikulum.pdf").write_bytes(
        _build_pdf_bytes(["PROPOSAL WORKSHOP PENYUSUNAN PERANGKAT AJAR"])
    )
    (sandbox_dir / "Juknis_PPDB_2026.pdf").write_bytes(
        _build_pdf_bytes(["PETUNJUK TEKNIS PENERIMAAN PESERTA DIDIK BARU 2026"])
    )
    (sandbox_dir / "Catatan_Rapat_Harian.md").write_text(
        "# Catatan Rapat Harian Guru\n- Evaluasi mingguan pembelajaran kelas X\n",
        encoding="utf-8",
    )

    other_files: dict[str, bytes] = {
        "Rekap_Nilai_Semester_Ganjil.xlsx": b"PK\x03\x04Rekap Nilai Siswa Semester Ganjil\n"
        + bytes(rng.getrandbits(8) for _ in range(4096)),
        "Makro_Rekap_Absensi.xlsm": b"PK\x03\x04Macro Rekap Absensi Bulanan\n"
        + bytes(rng.getrandbits(8) for _ in range(4608)),
        "Materi_Presentasi_Bab1.pptx": b"PK\x03\x04Slide Presentasi Materi Bab 1\n"
        + bytes(rng.getrandbits(8) for _ in range(6144)),
        "Foto_Kegiatan_Upacara.jpg": b"\xff\xd8\xff\xe0Foto Kegiatan Sekolah\n"
        + bytes(rng.getrandbits(8) for _ in range(8192)),
        "Rekaman_Pembelajaran_Kelas.mp4": b"\x00\x00\x00\x18ftypmp42Rekaman Video Kelas\n"
        + bytes(rng.getrandbits(8) for _ in range(12288)),
        "Rekaman_Diskusi_MGMP.aac": b"\xff\xf1\x50\x80Audio Diskusi MGMP\n"
        + bytes(rng.getrandbits(8) for _ in range(7168)),
        "Arsip_Backup_Soal_Lama.zip": b"PK\x03\x04Arsip Soal Tahun Lalu\n"
        + bytes(rng.getrandbits(8) for _ in range(5120)),
    }
    for filename, payload in other_files.items():
        (sandbox_dir / filename).write_bytes(payload)

    # 9. Grup Duplikat Kompleks (SHA-256 + Skor Kualitas Nama)
    # 9a. Pasangan #1 (RPP_Matematika_Kelas_10.pdf wajib menang atas nama WA generik)
    dup_rpp_bytes = _build_pdf_bytes(
        [
            "RENCANA PELAKSANAAN PEMBELAJARAN",
            "Matematika Kelas X Semester Ganjil",
        ]
    )
    (sandbox_dir / "DOC-20261118-WA0099.pdf").write_bytes(dup_rpp_bytes)
    (sandbox_dir / "RPP_Matematika_Kelas_10.pdf").write_bytes(dup_rpp_bytes)

    # 9b. Grup 3-arah #2 (Soal_UAS_Biologi.pdf wajib menang atas pola '(1)' dan '- Copy')
    dup_soal_bytes = _build_pdf_bytes(
        [
            "SOAL UJIAN AKHIR SEMESTER BIOLOGI",
            "Kelas XI IPA",
        ]
    )
    (sandbox_dir / "Soal_UAS_Biologi.pdf").write_bytes(dup_soal_bytes)
    (sandbox_dir / "Soal_UAS_Biologi (1).pdf").write_bytes(dup_soal_bytes)
    (sandbox_dir / "Soal_UAS_Biologi - Copy.pdf").write_bytes(dup_soal_bytes)

    # 9c. Pasangan #3 pada file Perlu Cek Manual (ekstensi tak dikenal)
    dup_unknown_bytes = b"DATA-LAMPIRAN-SERVER-IDENTIK\x00" + bytes(
        rng.getrandbits(8) for _ in range(3584)
    )
    (sandbox_dir / "lampiran_server.dat").write_bytes(dup_unknown_bytes)
    (sandbox_dir / "lampiran_server (1).dat").write_bytes(dup_unknown_bytes)

    # 10. File Installer & Sementara Usang vs Baru
    now = time.time()
    age_45_days = now - (45 * 86400)
    age_60_days = now - (60 * 86400)
    age_2_days = now - (2 * 86400)

    installer_path = sandbox_dir / "ZoomInstaller.exe"
    installer_path.write_bytes(
        b"MZ\x90\x00Installer Aplikasi Zoom\n"
        + bytes(rng.getrandbits(8) for _ in range(32768))
    )
    os.utime(installer_path, (age_45_days, age_45_days))

    old_crdownload = sandbox_dir / "Unduhan_Video_Macet.crdownload"
    old_crdownload.write_bytes(
        b"CRDOWNLOAD-PARTIAL\n" + bytes(rng.getrandbits(8) for _ in range(24576))
    )
    os.utime(old_crdownload, (age_45_days, age_45_days))

    old_tmp = sandbox_dir / "cache_export_lama.tmp"
    old_tmp.write_bytes(
        b"TMP-CACHE-EXPORT\n" + bytes(rng.getrandbits(8) for _ in range(18432))
    )
    os.utime(old_tmp, (age_60_days, age_60_days))

    fresh_tmp = sandbox_dir / "draft_baru.tmp"
    fresh_tmp.write_bytes(
        b"TMP-DRAFT-BARU\n" + bytes(rng.getrandbits(8) for _ in range(4096))
    )
    os.utime(fresh_tmp, (age_2_days, age_2_days))

    # 11. Dua Subfolder Terlindungi (tidak boleh disentuh oleh pemindaian aplikasi)
    protected_dir_1 = sandbox_dir / "Folder_Pribadi_Jangan_Disentuh"
    protected_dir_1.mkdir(parents=True, exist_ok=True)
    (protected_dir_1 / "catatan_penting.txt").write_text(
        "Catatan pribadi guru di dalam subfolder — jangan dipindahkan atau diubah oleh aplikasi.\n",
        encoding="utf-8",
    )

    protected_dir_2 = sandbox_dir / "Arsip_Pribadi_2025"
    protected_dir_2.mkdir(parents=True, exist_ok=True)
    (protected_dir_2 / "dokumen_rahasia.pdf").write_bytes(
        _build_pdf_bytes(["ARSIP PRIBADI TAHUN 2025", "Dokumen Tersimpan Aman"])
    )

    return sandbox_dir


if __name__ == "__main__":
    created_dir = seed_demo_sandbox()
    top_files = sum(1 for p in created_dir.iterdir() if p.is_file())
    subfolders = sum(1 for p in created_dir.iterdir() if p.is_dir())
    print(
        f"Berhasil menyiapkan {top_files} file simulasi dan {subfolders} subfolder terlindungi di: {created_dir}"
    )
