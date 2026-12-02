# Backlog Pengembangan Pasca-UAS (v0.5.0+ — Gelombang 3)

Dokumen ini mencatat seluruh *issue* hasil audit Swarm yang sengaja ditunda ke rilis **v0.5.0+** setelah perbaikan keamanan inti (Gelombang 1) serta stabilitas/performa UI & aturan (Gelombang 2) selesai pada **v0.4.0**.

---

## Daftar Issue Prioritas Sedang

### #19 — Generalisasi Pembersihan Folder Kategori Kosong Pasca-Kegagalan `execute_plan()`
- **Prioritas:** SEDANG
- **File Terkait:** `core/organizer.py` (`execute_plan`, `_cleanup_failed_empty_dir`)
- **Skenario Singkat:** Penanganan dasar penghapusan satu folder kosong baru saat gagal pindah sudah ditambahkan lewat `_cleanup_failed_empty_dir()`, namun jika folder tujuan bersarang atau gagal parsial meninggalkan sub-folder baru setelah beberapa percobaan, perlu pembersihan menyeluruh di akhir batch.
- **Usulan Solusi:** Buat folder target secara *lazy* (tepat sebelum atau hanya untuk transaksi sukses) atau sapu bersih seluruh direktori baru yang masih kosong di blok `finally:` `execute_plan()` secara rekursif dari leaf ke parent dan sinkronkan dengan `created_dirs`.

### #20 — Batas Panjang Path Windows (`MAX_PATH` 260) & Batas Nama File `NAME_MAX` (255 Byte)
- **Prioritas:** SEDANG
- **File Terkait:** `core/scanner.py` (`propose_smart_name`, `_extract_clean_title`), `core/organizer.py` (`resolve_conflict_path`, `execute_plan`)
- **Skenario Singkat:** Di Windows tanpa `LongPathsEnabled`, file di jalur dalam (mis. folder sinkronisasi OneDrive >240 karakter) yang dipindah ke subfolder kategori atau mendapat Smart Rename panjang melewati batas 260 karakter; atau nama file mendekati 255 byte ditambah sufiks `_1` melebihi `NAME_MAX` sehingga `rename()` gagal `OSError`.
- **Usulan Solusi:** Tambahkan pembatas panjang nama berbasis UTF-8 byte (`<= 180` byte aman untuk Smart Rename dan pangkas stem saat menambah `_N` di `resolve_conflict_path()`), serta tampilkan pesan error spesifik saat batas panjang path sistem operasi terlampaui.

### #21 — Pemindahan Lintas Partisi/Mount (`EXDEV`) & Ketahanan `scan_directory()` terhadap Error 1 Entri
- **Prioritas:** SEDANG
- **File Terkait:** `core/organizer.py` (`execute_plan`, `undo_last_operation`), `core/scanner.py` (`scan_directory`, `_should_ignore_entry`)
- **Skenario Singkat:** Jika subfolder tujuan adalah junction/mount point lintas drive (`/mnt/data` atau `D:\Videos`), `Path.rename()` gagal dengan `EXDEV`/`WinError 17` dan memunculkan pesan keliru *"sedang dibuka"*. Sementara itu, error I/O dari 1 file bermasalah saat iterasi direktori berisiko memengaruhi kelancaran pemindaian folder.
- **Usulan Solusi:** Deteksi `errno.EXDEV` di `execute_plan()`/`undo_last_operation()` dengan pesan yang akurat (atau mekanisme *copy-verify-trash* aman bila diizinkan aturan `safe-file-ops`), serta bungkus pemrosesan per entri pada `scan_directory()` dengan penanganan `OSError` per file agar folder tetap terpindai penuh.

### #22 — Konsistensi Nama Folder Karantina Dinamis, Folder Kosong Pasca-Pembersihan, Input `""`, & Catatan Undo
- **Prioritas:** SEDANG
- **File Terkait:** `core/organizer.py` (`QUARANTINE_FOLDER`, `empty_quarantine_to_trash`, `undo_last_operation`), `ui/main_window.py` (`_on_organize_finished`, `start_empty_quarantine`)
- **Skenario Singkat:** Mengubah nilai `quarantine_folder` di file aturan JSON belum sinkron ke `SafeFileOrganizer.empty_quarantine_to_trash()` karena masih mengacu ke `QUARANTINE_FOLDER` statis. Selain itu, setelah karantina dikosongkan ke Tempat Sampah, folder kosong karantina masih tersisa dan klik Undo melaporkan file tersebut seakan *"dipindahkan manual di luar aplikasi"*.
- **Usulan Solusi:** Teruskan nama `quarantine_folder` dari konfigurasi aturan ke `SafeFileOrganizer` & teks dialog UI, hapus folder karantina bila benar-benar kosong setelah `send2trash`, dan tandai atau saring transaksi karantina yang memang sudah dibersihkan oleh aplikasi agar pesan Undo akurat.

### #23 — Evaluasi Ulang Urutan Ekstensi Office vs Kata Kunci & Hierarki Kaku Kategori Guru
- **Prioritas:** SEDANG
- **File Terkait:** `core/scanner.py` (`determine_category`), `data/default_rules.json`
- **Skenario Singkat:** Pada Mode Guru, pencocokan ekstensi berjalan lebih dulu daripada kata kunci, sehingga `Bank_Soal_Quizizz.xlsx` jatuh ke `Administrasi_dan_Nilai` (karena `.xlsx`) dan `Sosialisasi_PPDB_2026.pptx` jatuh ke `Materi_dan_Bahan_Ajar` (karena `.pptx`). Hierarki kaku `Administrasi -> Soal -> Materi` juga membuat `Soal_Nilai_Mutlak.pdf` atau `Materi_Teks_Proposal.pdf` masuk ke `Administrasi_dan_Nilai`.
- **Usulan Solusi:** Terapkan sistem *scoring* berbobot (kata kunci judul/filename spesifik lebih tinggi daripada ekstensi Office generik seperti `.xlsx`/`.pptx`) dan gunakan prioritas konteks awal (`Soal_` / `Materi_` mengalahkan kata kunci sekunder seperti `nilai` atau `proposal`).

### #25 — Batas Keras `MAX_TITLE_WORDS = 7`, `CLASSIFICATION_TEXT_LIMIT = 400`, & Tier 2 Whitelist Kop/Lampiran
- **Prioritas:** SEDANG
- **File Terkait:** `core/scanner.py` (`MAX_TITLE_WORDS`, `CLASSIFICATION_TEXT_LIMIT`, `_clean_title_words`, `_extract_clean_title`, `determine_category`)
- **Skenario Singkat:** Dokumen resmi dengan kop panjang (>400 karakter) atau judul 8–12 kata (mis. `"SOAL PENILAIAN AKHIR SEMESTER GANJIL MATA PELAJARAN MATEMATIKA KELAS XI"`) ditolak `MAX_TITLE_WORDS = 7`, sehingga filter Tier 2 malah memilih baris `"Lampiran: ..."` atau `"Perihal: ..."` atau kop instansi singkat.
- **Usulan Solusi:** Naikkan `CLASSIFICATION_TEXT_LIMIT` setelah menyaring baris kop terlebih dahulu sebelum klasifikasi teks, izinkan kandidat judul hingga ~12 kata (lalu ringkas menjadi 6 kata paling bermakna), dan turunkan skor baris `Lampiran:`/`Perihal:` pada pemilihan kandidat judul.

### #26 — Wildcard `.*$` pada `generic_filename_patterns` yang Menimpa Nama File Bermakna
- **Prioritas:** SEDANG
- **File Terkait:** `data/text_rules.json` (`generic_filename_patterns`), `core/scanner.py` (`_is_generic_filename`, `scan_directory`)
- **Skenario Singkat:** File yang sudah diberi nama oleh pengguna seperti `Doc1_RPP_Matematika.pdf`, `IMG_2026_Surat_Undangan.pdf`, atau `CamScanner_Sertifikat_Lomba.pdf` masih terdeteksi generik karena pola `^doc[-_]?\\d+.*$` dan `^camscanner.*$` berakhiran `.*$`, sehingga memicu usulan rename yang menimpa konteks asli.
- **Usulan Solusi:** Persempit pola generik agar hanya cocok ketika setelah awalan (`DOC-`, `IMG_`, `CamScanner`) tidak terdapat kata bermakna (misal hanya diikuti tanggal, jam, atau nomor urut).

### #29 — Detail Dialog Hasil `_on_organize_finished` (Karantina Usang, Pemotongan `[:5]`, & Kasus 0 Berhasil)
- **Prioritas:** SEDANG
- **File Terkait:** `ui/main_window.py` (`start_organize`, `_on_organize_finished`, `_on_undo_finished`, `_on_empty_quarantine_finished`)
- **Skenario Singkat:** Saat pengguna merapikan hanya file sementara usang (`.tmp`/`.crdownload` menuju `_Karantina_Duplikat`), dialog sukses masih menulis *"dirapikan ke folder kategorinya"* tanpa menyebut karantina; jika >5 file gagal, sisanya terpotong tanpa keterangan `"...dan N lainnya"`; dan saat 0 berhasil dialog masih menyarankan menekan **Undo**.
- **Usulan Solusi:** Pisahkan penghitung `planned_quarantined` (duplikat + usang karantina) dari `planned_normal`, tambahkan ringkasan `"...dan N catatan lainnya"` ketika `len(errors) > 5`, dan tampilkan pesan khusus bila `success_count == 0`.

### #30 — Umpan Balik Visual Drag-and-Drop Input Tidak Valid, Multi-Folder, & Shortcut `.lnk` Folder Windows
- **Prioritas:** SEDANG
- **File Terkait:** `ui/widgets.py` (`CollapsibleDropZoneWidget.dragEnterEvent`, `dropEvent`), `core/safety.py`
- **Skenario Singkat:** Menarik 1 file (bukan folder) atau URL ke DropZone ditolak tanpa pesan penjelas mengapa kursor menolak; menarik beberapa folder sekaligus hanya memproses folder pertama; serta shortcut `.lnk` yang mengarah ke folder di Windows lolos `QFileInfo.isDir()` namun kosong saat dipindai `Path.is_dir()`.
- **Usulan Solusi:** Teruskan informasi error validasi ringan di status label / toast saat file non-folder atau multi-folder dijatuhkan (bahkan dengan konfirmasi target folder saat >1 folder), dan deteksi shortcut `.lnk` untuk memberi arahan memilih folder aslinya.

### #36 — Dukungan PDF Terenkripsi AES-128/AES-256 (Owner-Protected)
- **Prioritas:** SEDANG
- **File Terkait:** `requirements.txt`, `core/scanner.py` (`_extract_pdf_first_page_text`)
- **Skenario Singkat:** PDF resmi (e-Rapor/Dapodik/Kemendikbud) bernama generik yang diproteksi *owner password* AES-128/AES-256 (tanpa *user password*) gagal memanggil `reader.decrypt("")` pada `pypdf` karena paket `cryptography>=3.1` tidak terpasang, sehingga ekstraksi teks dan Smart Rename dilewati diam-diam.
- **Usulan Solusi:** Evaluasi penambahan dependensi `cryptography>=42.0.0` di `requirements.txt` (sesuai analisis ukuran bundle PyInstaller Windows/macOS/Linux) agar `pypdf` dapat mendekripsi PDF owner-protected dengan password kosong.

---

## Daftar Issue Prioritas Ringan

### #37 — Notifikasi Konflik Nama (`_1`, `_2`) Saat Pemulihan Undo
- **Prioritas:** RINGAN
- **File Terkait:** `core/organizer.py` (`undo_last_operation`), `ui/main_window.py` (`_on_undo_finished`)
- **Skenario Singkat:** Jika pengguna membuat file baru dengan nama yang sama di folder asal sebelum menekan Undo, `resolve_conflict_path()` memulihkan file lama menjadi `NamaFile_1.pdf`, namun dialog tetap menyebut file kembali *"beserta nama aslinya"* tanpa memberi tahu adanya sufiks konflik.
- **Usulan Solusi:** Catat pasangan `(nama_lama, nama_hasil_konflik)` saat Undo dan tampilkan informasi nama baru tersebut di daftar catatan dialog `_on_undo_finished`.

### #38 — Perbaikan Tokenisasi Kata Berapostrof/Beraksen & Kapitalisasi Singkatan/Romawi
- **Prioritas:** RINGAN
- **File Terkait:** `core/scanner.py` (`_title_word_pattern`, `_extract_clean_title`)
- **Skenario Singkat:** Pola `[A-Za-z0-9]+` memecah kata berapostrof (`Qur'an`, `Jum'at`) menjadi dua token dan menghilangkan huruf beraksen (`Résumé`), sedangkan `.capitalize()` mengubah singkatan/angka Romawi (`LKPD`, `PPKn`, `SMA`, `XII`) menjadi `Lkpd`, `Ppkn`, `Sma`, `Xii`.
- **Usulan Solusi:** Perluas tokenisasi judul agar mendukung apostrof internal serta huruf Unicode latin, dan simpan daftar singkatan/angka Romawi umum di `data/text_rules.json` untuk dipertahankan kapitalisasinya.

### #39 — Progress Bar 2-Fase Halus & Transisi `EmptyStateWidget` Saat Pindai Awal
- **Prioritas:** RINGAN
- **File Terkait:** `ui/worker.py` (`ScanWorker.run`), `ui/main_window.py` (`_reset_stale_scan_view`, `start_scan`, `_on_scan_finished`)
- **Skenario Singkat:** Pada folder berisi banyak file dan duplikat, progres sempat bergerak dari fase pemindaian `0% -> 100%` lalu ke fase hashing duplikat `0% -> 100%` (terlihat melonjak mundur); selain itu peralihan dari folder kosong ke pemindaian baru perlu menjaga area konten tidak menampilkan kartu lama.
- **Usulan Solusi:** Petakan rentang progres `ScanWorker` menjadi skala tunggal berkesinambungan (misal `0%–55%` untuk `scan_directory` dan `55%–95%` untuk `mark_duplicates` dengan *throttling* tiap ~1–2% agar tidak membanjiri sinyal Qt).

### #40 — Kontras Teks Rename Ditolak (WCAG AA >= 4,5:1), Label `.tmp`/`.crdownload`, & Word-Wrap `RenameBannerWidget`
- **Prioritas:** RINGAN
- **File Terkait:** `ui/styles.qss` (`QLabel#RenameSuggLabel[approved="false"]`), `ui/widgets.py` (`RenameBannerWidget`, `PreviewTableWidget.populate_items`)
- **Skenario Singkat:** Warna teks usulan rename yang ditolak (`#94A3B8` di atas `#FFFFFF`, ukuran `11px`) memiliki rasio kontras ~2,56:1 (di bawah target WCAG AA 4,5:1); `RenameBannerWidget.info_label` pada jendela sempit DPI 125% berisiko melebar tanpa word-wrap; serta file `.tmp`/`.crdownload` usang memakai label badge `"Installer Usang"`.
- **Usulan Solusi:** Gelapkan warna teks `approved="false"` menjadi minimal `#475569` dengan ukuran >= 12px/13px, aktifkan `setWordWrap(True)` pada `RenameBannerWidget.info_label`, dan bedakan label status `"File Sementara Usang"` untuk `.tmp`/`.crdownload`.

### #41 — Penanganan `OSError` pada `get_user_data_dir()` & Pengabaian `XDG_DATA_HOME` Relatif
- **Prioritas:** RINGAN
- **File Terkait:** `core/paths.py` (`get_user_data_dir`), `core/organizer.py` (`SafeFileOrganizer.__init__`), `ui/worker.py` (`OrganizeWorker.run`)
- **Skenario Singkat:** Jika `XDG_DATA_HOME` bernilai path relatif atau direktori data pengguna (`APPDATA`/`~/.local/share`) tidak dapat ditulis (`PermissionError`/`NotADirectoryError`), `data_dir.mkdir()` melempar `OSError` tak tertangani di inisialisasi worker dan menampilkan pesan error umum tentang file sedang terbuka.
- **Usulan Solusi:** Abaikan `XDG_DATA_HOME` yang tidak absolut (`not Path(xdg_data).is_absolute()`), bungkus pembuatan folder data dengan fallback aman/error eksplisit izin folder data aplikasi, dan bedakan pesan errornya di UI.

### #42 — Penghapusan Folder Kategori Berisi `.DS_Store`/`Thumbs.db` Saat Undo & Akurasi Pesan `send2trash` Linux
- **Prioritas:** RINGAN
- **File Terkait:** `core/organizer.py` (`undo_last_operation`, `empty_quarantine_to_trash`), `core/safety.py` / `data/default_rules.json`
- **Skenario Singkat:** Jika folder kategori baru sempat dibuka di Finder macOS (`.DS_Store`) atau Explorer Windows (`Thumbs.db`) sebelum pengguna klik **Undo**, `any(dir_path.iterdir())` bernilai `True` sehingga folder kosong gagal dihapus. Di Linux, kegagalan `send2trash` pada media eksternal tanpa Trash atau file read-only menampilkan pesan umum *"sedang dibuka"*.
- **Usulan Solusi:** Saat mengecek kekosongan direktori pada Undo, anggap folder kosong apabila hanya berisi file metadata sistem non-berharga (`.DS_Store`, `Thumbs.db`, `desktop.ini`) yang dapat ikut dibersihkan ke Trash/dihapus aman sesuai aturan, serta tangkap `TrashPermissionError` pada `empty_quarantine_to_trash()` dengan pesan khusus media eksternal.
