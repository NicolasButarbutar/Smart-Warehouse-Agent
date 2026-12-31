# Smart Warehouse Agent

### Agen Cerdas untuk Optimasi Gudang dan Pencarian Pengetahuan Enterprise

<div align="center">

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Dikelola dengan uv](https://img.shields.io/badge/dependency%20manager-uv-6C5CE7?style=for-the-badge)](https://docs.astral.sh/uv/)
[![Lisensi MIT](https://img.shields.io/badge/lisensi-MIT-green.svg?style=for-the-badge)](LICENSE)
[![Versi](https://img.shields.io/badge/versi-v0.4--milestone4-blue?style=for-the-badge)](#rencana-pengembangan-roadmap)
[![Status Proyek](https://img.shields.io/badge/status-on%20progress-yellow?style=for-the-badge)](#rencana-pengembangan-roadmap)

</div>

Smart Warehouse Agent adalah proyek AI mahasiswa yang dikembangkan bertahap selama satu semester. Proyek ini mencakup pencarian rute gudang berbasis graf, penjadwalan shift staf menggunakan CSP, basis pengetahuan dokumen enterprise dengan pencarian semantik dan hybrid, serta agen ReAct yang mengorkestrasi semuanya dengan LLM, RAG, dan MCP.

---

## Isi Dokumen

1. [Ringkasan Proyek](#ringkasan-proyek)
2. [Tujuan](#tujuan)
3. [Latar Belakang Masalah](#latar-belakang-masalah)
4. [Pendekatan AI yang Digunakan](#pendekatan-ai-yang-digunakan)
5. [Spesifikasi PEAS](#spesifikasi-peas)
6. [Kemampuan Sistem](#kemampuan-sistem)
7. [Alur Kerja Sistem](#alur-kerja-sistem)
8. [Arsitektur Sistem](#arsitektur-sistem)
9. [Rencana Pengembangan (Roadmap)](#rencana-pengembangan-roadmap)
10. [Struktur Direktori](#struktur-direktori)
11. [Persiapan & Instalasi](#persiapan--instalasi)
12. [Menjalankan Program](#menjalankan-program)
13. [Catatan Model dan Batasan](#catatan-model-dan-batasan)
14. [Studi Kasus](#studi-kasus)
15. [Rencana Lanjutan](#rencana-lanjutan)
16. [Anggota Tim](#anggota-tim)
17. [Lisensi](#lisensi)

---

## Ringkasan Proyek

Di banyak gudang, keputusan meletakkan dan mengambil barang masih mengandalkan intuisi staf, bukan perhitungan sistematis atas jarak tempuh, kepadatan lorong, maupun karakteristik barang itu sendiri. Selain itu, penjadwalan shift staf seringkali dilakukan secara manual sehingga rawan melanggar regulasi ketenagakerjaan (batas jam kerja, aturan istirahat antar-shift, ketersediaan staf).

Smart Warehouse Agent menjawab tantangan tersebut melalui empat modul:

- **Modul Pencarian Graf** — merepresentasikan denah gudang sebagai graf berbobot dan menjalankan UCS/A* untuk menemukan lintasan put-away/retrieval optimal.
- **Modul Constraint Solver** — memodelkan penjadwalan shift staf sebagai CSP (*Constraint Satisfaction Problem*) dan menggunakannya untuk menghasilkan jadwal yang legal, efisien, dan terverifikasi secara matematis.
- **Modul Basis Pengetahuan (Milestone 3)** — mengindeks dokumen SOP, kebijakan, manual, dan regulasi dalam ChromaDB serta menyediakan pencarian semantik dan hybrid dengan penolakan kueri di luar domain.
- **Agen ReAct (Milestone 4)** — agen berbasis LLM (Gemini) yang bernalar langkah demi langkah, memilih antara pencarian dokumen (RAG) dan alat gudang lewat protokol MCP, mengoreksi diri saat alat menolak atau pencarian kurang relevan, lalu menjawab dengan sitasi dokumen atau menolak dengan aman.

## Tujuan

- Menekan total jarak/waktu tempuh selama proses put-away maupun picking.
- Mendorong pemanfaatan ruang penyimpanan gudang seoptimal mungkin.
- Menurunkan potensi salah taruh atau salah ambil barang akibat keputusan manual.
- Menghadirkan baseline algoritma pencarian (UCS & A*) sebagai pijakan awal optimasi keputusan penyimpanan dan rute.
- Menghasilkan jadwal shift staf yang memenuhi semua batasan bisnis & regulasi ketenagakerjaan secara otomatis melalui CSP solver.
- Memudahkan pencarian informasi operasional dalam korpus enterprise melalui embeddings, filter metadata, dan evaluasi kueri out-of-domain.
- Menghadirkan agen yang menjawab pertanyaan operasional gudang secara terkendali: angka dari alat, aturan dari dokumen bersitasi, dan penolakan aman bila tidak ada dasar.
- Membuka ruang pengembangan lanjutan berupa prediksi permintaan dan slotting yang adaptif.

## Latar Belakang Masalah

Beberapa persoalan nyata yang melatarbelakangi proyek ini:

- Rak penyimpanan tidak terisi optimal karena barang kerap ditaruh di slot yang tidak cocok dengan kategori/ukurannya.
- Durasi pengambilan barang (picking time) membengkak sebab barang yang laris (fast-moving) belum tentu berada di titik yang strategis.
- Salah catat lokasi barang memperbesar risiko selisih data stok.
- Penempatan barang masih bersifat reaktif, belum memperhitungkan pola permintaan atau keterkaitan antar-pesanan.
- Sistem manual sulit menyesuaikan diri ketika volume pesanan melonjak, misalnya pada momen promosi besar.
- Penjadwalan shift staf manual rawan melanggar aturan ketenagakerjaan (batas jam kerja, larangan shift malam diikuti shift pagi, kuota staf minimum per shift).
- Informasi operasional tersebar dalam SOP, kebijakan, manual, dan regulasi; pencarian kata kunci sering gagal saat karyawan menggunakan istilah atau sinonim yang berbeda.

## Pendekatan AI yang Digunakan

### Milestone 1 — Pencarian Berbasis Graf (UCS & A*)

Denah gudang diubah menjadi graf berbobot: node mewakili dock, persimpangan lorong, dan slot rak; edge mewakili jarak/waktu tempuh sesungguhnya.

- **UCS** (*Uniform Cost Search*): menjamin lintasan berbiaya minimum dengan f(n) = g(n).
- **A\*** dengan heuristik Manhattan: mempercepat pencarian dengan f(n) = g(n) + h(n) sambil tetap menjamin optimalitas.

### Milestone 2 — Constraint Solver Berbasis CSP

Penjadwalan shift staf dimodelkan sebagai CSP formal:

**Pemodelan Matematis:**

```
Variabel  X = { X_{d,t,k} | d ∈ Days, t ∈ {Morning, Afternoon, Night}, k ∈ {1..slots} }
Domain    D_{d,t,k} ⊆ Staff  (staf yang tersedia pada slot tersebut)
Batasan   C = { C1, C2, C3, C4 }

  C1 (AllDiff/hari)  : ∀ d, ∀ i≠j pada hari d → X_i ≠ X_j
  C2 (Istirahat)     : ∀ s — jika s bekerja NIGHT hari d → s ∉ MORNING hari d+1
  C3 (Kapasitas)     : jumlah slot per shift ∈ [min_cap, max_cap]  (struktural)
  C4 (Batas Jam)     : ∀ s ∈ Staff — Σ jam_kerja(X=s) ≤ max_hours_per_week
```

**Algoritma:**

1. **AC-3** (*Arc Consistency 3*) — propagasi batasan untuk memangkas domain sebelum pencarian.
2. **Backtracking + MRV + LCV + Forward Checking** — pencarian solusi dengan heuristik:
   - MRV (*Minimum Remaining Values*): pilih variabel dengan domain terkecil dahulu.
   - LCV (*Least Constraining Value*): urutkan nilai yang paling sedikit memangkas domain tetangga.
   - Forward Checking: pangkas domain tetangga langsung setelah setiap penugasan.

### Milestone 3 — Basis Pengetahuan dan Vector Semantic Search

Korpus enterprise berisi 18 dokumen SOP, kebijakan, manual, dan regulasi dalam format PDF, Markdown, dan teks. Pipeline membersihkan teks, mempertahankan struktur bab, lalu memotongnya secara word-aware dengan overlap yang selaras kalimat. Sentence-Transformers menghasilkan embedding yang dinormalisasi dan ChromaDB menyimpan vektor secara persisten dengan jarak cosine.

- **Pencarian vektor** — menemukan potongan berdasarkan kemiripan makna.
- **Pencarian hybrid** — menggabungkan peringkat vektor dan BM25 dengan Reciprocal Rank Fusion (RRF), serta mendukung filter metadata.
- **Penolakan out-of-domain** — mengkalibrasi ambang cosine menggunakan kueri dev agar pertanyaan yang tidak didukung korpus dapat ditolak.
- **Evaluasi temu balik** — mengukur Hit@k, MRR, Answer@3, cosine similarity, dan presisi/recall penolakan pada kueri test terpisah.

### Milestone 4 — Agen ReAct: LLM + RAG + MCP

Agen (`src/agent_core.py`) menjalankan siklus ReAct: model menulis alasan, memilih satu atau beberapa alat (*function calling* manual, pemanggilan otomatis dimatikan), membaca observasi, lalu mengulang sampai menyusun jawaban akhir (maksimum 8 langkah).

- **Alat** — `cari_dokumen` (RAG lokal di atas retriever M3, bukan alat MCP) dan 9 alat server FastMCP: `cari_sku`, `cek_stok`, `daftar_item_rak`, `status_pesanan`, `daftar_pesanan`, `hitung_rute`, `usulkan_rak`, `buat_jadwal_shift`, `periksa_aturan_forklift`. Data operasional dibaca dari SQLite yang dibangun dari dataset JSON M2; rute memakai UCS/A* M1 dan jadwal memakai CSP M2.
- **Thought trace** — setiap alat punya argumen wajib `alasan` (satu kalimat: kenapa alat dipanggil). Agen mencatatnya sebagai thought di transkrip lalu membuangnya sebelum alat dijalankan.
- **Koreksi diri** — bila `cari_dokumen` berada di bawah ambang, kueri dirumuskan ulang (maksimum 2 kali). Bila alat MCP mengembalikan `ok: false` beserta `saran`, argumen diperbaiki dan dicoba ulang (maksimum 1 kali per alat). Panggilan duplikat ditolak. Galat alat tidak boleh dijawab dengan kalimat penolakan pengetahuan: agen meminta model merevisi jawabannya satu kali.
- **Sitasi dan penolakan** — setiap jawaban berbasis dokumen wajib memuat sitasi `[doc_id, bab]` yang benar-benar diambil pada sesi itu; sitasi tidak valid diperbaiki satu kali; bila masih merujuk bab yang tidak pernah diambil, jawaban diganti penolakan baku, dan bila hanya kurang sitasi, jawaban diberi peringatan. Ambang cosine (tau) hanya menjadi sinyal; keterjawaban diverifikasi model. Tanpa dasar di korpus, agen menolak.
- **Galat terstruktur** — alat dan agen mengembalikan `{ok, kode, pesan, saran}`, bukan exception mentah.

## Spesifikasi PEAS

| Komponen | Penjabaran pada Smart Warehouse Agent |
| --- | --- |
| **Performance Measure** | Total jarak/waktu tempuh put-away & picking, tingkat pemanfaatan ruang penyimpanan, rata-rata waktu penyelesaian pesanan, tingkat kesalahan penempatan/pengambilan, serta kepatuhan jadwal shift terhadap batasan regulasi ketenagakerjaan. |
| **Environment** | Denah gudang berupa graf rak/lorong, status keterisian tiap slot, atribut SKU (dimensi, berat, kategori, turnover rate), antrean pesanan masuk/keluar, daftar staf & ketersediaannya. |
| **Actuators** | Perintah gerak ke AGV/perangkat genggam petugas, pembaruan status slot pada sistem WMS, instruksi ke conveyor/sorter, pembaruan pick-list digital/label rak, dan penerbitan jadwal shift staf. |
| **Sensors** | Pemindai barcode/RFID, sensor berat & dimensi di dock penerimaan, kamera/computer vision untuk memantau keterisian dan kepadatan lorong, dan feed data real-time dari WMS/ERP. |

## Kemampuan Sistem

- **Pemodelan Graf Gudang** — mengubah denah gudang menjadi graf berbobot lengkap dengan jarak/waktu tempuh antar-titik.
- **Rekomendasi Put-away** — menyarankan lokasi penyimpanan optimal memakai baseline UCS.
- **Optimasi Rute Pengambilan** — menghitung rute pengambilan tercepat memakai A* dengan heuristik Manhattan distance.
- **Perbandingan Biaya & Performa** — membandingkan biaya lintasan serta jumlah node yang dijelajahi antara UCS dan A*.
- **Penjadwalan Shift Staf (CSP)** — menghasilkan jadwal shift yang memenuhi semua batasan regulasi ketenagakerjaan secara otomatis.
- **Analisis Sensitivitas** — menguji kinerja solver pada berbagai skala masalah dan melaporkan waktu konvergensi.
- **Basis Pengetahuan Enterprise (M3)** — memproses dokumen PDF/Markdown/teks menjadi potongan ber-overlap dan mengindeks embedding pada ChromaDB persisten.
- **Pencarian Semantik & Hybrid (M3)** — mencari berdasarkan makna maupun kecocokan istilah, menyaring metadata, dan menolak kueri di luar cakupan korpus.
- **Benchmark Temu Balik (M3)** — membandingkan model dan parameter chunking pada kueri dev, lalu melaporkan evaluasi terpisah pada kueri test.
- **Agen ReAct dengan RAG + MCP (M4)** — menjawab pertanyaan campuran (stok, rute, jadwal, kebijakan) dengan memilih alat yang tepat dan mengurutkannya secara bertahap.
- **Koreksi Diri dan Penolakan Aman (M4)** — merumuskan ulang kueri, memperbaiki argumen berdasarkan saran alat, memvalidasi sitasi, dan menolak bila tidak ada dasar.
- **Transkrip Thought Trace (M4)** — menyimpan pertanyaan, thought, aksi, observasi, dan jawaban dalam `.json` dan `.md` untuk setiap sesi.
- *(Lanjutan)* **Kesadaran Slot Stok** — rekomendasi slotting berdasarkan kategori dan turnover barang.
- *(Lanjutan)* **Slotting Berbasis Permintaan** — penyesuaian slotting mengikuti prediksi pola permintaan.

## Alur Kerja Sistem

```mermaid
flowchart TD
    A[Data Gudang & Pesanan Masuk] --> B[Pembentukan Graf Gudang]
    B --> C[Mesin Pencarian: UCS / A*]
    C --> D[Rekomendasi Lokasi & Rute]
    D --> E[Dieksekusi oleh Petugas / AGV]
    E --> F[Pemantauan & Pembaruan Okupansi]

    G[Data Staf & Aturan Regulasi] --> H[Pemodelan CSP Formal]
    H --> I[AC-3: Propagasi Batasan]
    I --> J[Backtracking MRV+LCV]
    J --> K[Jadwal Shift Staf Legal]
    K --> L[Analisis Sensitivitas & Verifikasi]

    M[Korpus SOP, Kebijakan, Manual, Regulasi] --> N[Prapemrosesan & Word-Aware Chunking]
    N --> O[Sentence-Transformers Embeddings]
    O --> P[(ChromaDB Persisten)]
    Q[Kueri Pengguna] --> R[Pencarian Vektor / BM25 / Hybrid]
    P --> R
    R --> S{Cosine melewati ambang?}
    S -->|Ya| T[Potongan Relevan + Metadata]
    S -->|Tidak| V[Penolakan Kueri OOD]
```

Alur agen pada Milestone 4:

```mermaid
flowchart TD
    Q[Pertanyaan Pengguna] --> A["Agen ReAct: alasan dan pilih alat"]
    A --> R["cari_dokumen: RAG lokal"]
    A --> M["Server FastMCP: 9 alat gudang"]
    R --> O[Observasi]
    M --> O
    O --> K{"Galat atau di bawah ambang?"}
    K -->|Ya| C["Koreksi diri: perbaiki argumen atau rumuskan ulang kueri"]
    C --> A
    K -->|Tidak| A
    A --> J[Jawaban Akhir]
    J --> X{Sitasi valid?}
    X -->|Ya| T["Jawaban + transkrip thought trace"]
    X -->|Tidak| P["Perbaikan satu kali, lalu penolakan atau peringatan"]
```

## Arsitektur Sistem

```mermaid
flowchart LR
    U["Pengguna: agent_cli.py / run_scenarios.py"] --> AG["Agen ReAct: agent_core.py"]
    AG <--> LLM["Gemini API: llm_client.py"]
    AG --> RAG["cari_dokumen: RAG lokal, kb_tool.py"]
    RAG --> KB[("ChromaDB persisten")]
    AG <-->|MCP stdio| MCP["Server FastMCP: mcp_server.py, 9 alat"]
    MCP --> DB[("SQLite: data/warehouse.db")]
    MCP --> S["UCS / A*: warehouse_search.py"]
    MCP --> C["CSP solver: solver.py"]
    J["Dataset JSON: data/raw"] -.->|membangun| DB
    AG --> T["results/transcripts/"]
```

- **Agen ReAct** (`agent_core.py`) — loop orkestrasi, batas koreksi diri, validasi sitasi, dan transkrip.
- **Klien LLM** (`llm_client.py`) — pembungkus Gemini via `google-genai`; model diatur lewat `GEMINI_MODEL`.
- **RAG lokal** (`kb_tool.py`) — adaptor di atas retriever M3 (vektor, BM25, hybrid) yang mengembalikan potongan beserta `doc_id`, bab, dan sinyal ambang.
- **Server FastMCP** (`mcp_server.py`) — 9 alat gudang lewat stdio; setiap alat memvalidasi argumen dan mengembalikan galat terstruktur.
- **SQLite** (`warehouse_db.py`) — `data/warehouse.db` dibangun dari dataset JSON M2; denah gudang tetap dibaca dari JSON lewat `load_warehouse_graph`.
- **Modul M1–M3** — pencarian UCS/A*, solver CSP, dan pipeline basis pengetahuan dibungkus adaptor, bukan diubah.

## Rencana Pengembangan (Roadmap)

| Milestone | Fokus Utama | Luaran | Status |
| --- | --- | --- | --- |
| **M1** | Perumusan Masalah & Perencanaan Proyek | Business problem framing, spesifikasi PEAS, formulasi ruang keadaan (X, A, T, G, C), baseline UCS/A*, dan repositori GitHub awal. | ✅ Selesai |
| **M2** | Constraint Solver & Pemodelan Matematis Formal | Pemodelan CSP formal (variabel, domain, batasan C1–C4), implementasi AC-3 + Backtracking MRV+LCV, analisis sensitivitas, dan pengujian otomatis lengkap. | ✅ Selesai |
| **M3** | Basis Pengetahuan Korpus & Vector Semantic Search | Korpus 18 dokumen enterprise, pipeline ingestion dan word-aware chunking, indeks ChromaDB persisten, hybrid search, serta benchmark temu balik dan penolakan kueri out-of-domain. | ✅ Selesai |
| **M4** | Orkestrasi Agen Cerdas: LLM + RAG + MCP | Agen ReAct (Gemini) dengan `cari_dokumen` (RAG M3), server FastMCP 9 alat di atas SQLite, koreksi diri, validasi sitasi, penolakan aman, dan transkrip thought trace skenario S1–S7. | ✅ Selesai |
| **M5** | Pengujian, Evaluasi & Presentasi Akhir | Pengujian sistem, evaluasi hasil, pembahasan keterbatasan, dokumentasi, dan presentasi akhir. | 🔲 Belum dimulai |

## Struktur Direktori

```text
smart-warehouse-agent/
├── README.md
├── LICENSE
├── .gitignore
├── .env.example                 ← Contoh konfigurasi: GEMINI_API_KEY, GEMINI_MODEL
├── .python-version
├── pyproject.toml, requirements.txt, uv.lock
├── Grup19-Tugas03.pdf           ← Laporan teknis M3
├── src/
│   ├── data_loader.py           ← M1/M2: pemuat dataset dan denah
│   ├── warehouse_search.py      ← M1: UCS / A*
│   ├── solver.py                ← M2: CSP (AC-3, Backtracking MRV+LCV)
│   ├── kb_pipeline.py           ← M3: CLI ingestion, pencarian, dan benchmark
│   ├── kb/                      ← M3: preprocess, chunking, embeddings, vector_store,
│   │                              lexical, retriever, ingest, evaluate, benchmark
│   ├── warehouse_db.py          ← M4: basis data SQLite dari dataset JSON
│   ├── mcp_server.py            ← M4: server FastMCP (9 alat gudang)
│   ├── kb_tool.py               ← M4: alat lokal cari_dokumen (RAG)
│   ├── llm_client.py            ← M4: klien Gemini dan FakeLLM untuk tes
│   ├── agent_core.py            ← M4: loop agen ReAct, koreksi diri, validasi sitasi
│   └── agent_cli.py             ← M4: REPL / satu pertanyaan + penyimpan transkrip
├── scripts/
│   └── run_scenarios.py         ← M4: skenario uji S1–S7 dengan Gemini asli
├── data/
│   ├── raw/                     ← Dataset JSON/CSV M2 dan corpus/ (18 dokumen + manifest)
│   ├── benchmark/queries.json   ← Kueri benchmark dev dan test M3
│   ├── processed/               ← kb_config.json (versi repo) dan artefak ingestion (dibuat saat berjalan)
│   ├── vectorstore/             ← Indeks ChromaDB persisten (dibuat saat ingest; tidak di-commit)
│   └── warehouse.db             ← SQLite M4 (dibuat oleh warehouse_db.py; tidak di-commit)
├── results/
│   ├── benchmark_results.json   ← Hasil benchmark M3
│   └── transcripts/             ← M4: transkrip thought trace S1–S7
│       ├── RINGKASAN.md         ← Tabel per skenario, thought terisi, temuan
│       ├── arsip_lite_prompt_lama/   ← Pembanding: gemini-3.5-flash-lite, prompt lama
│       └── arsip_lite_prompt_final/  ← Pembanding: gemini-3.5-flash-lite, prompt final sebelum argumen alasan
├── docs/
│   └── build_report_m3.py       ← Generator laporan teknis PDF M3
└── tests/
    ├── kb_helpers.py            ← HashingEmbedder: embedder deterministik untuk tes
    ├── test_warehouse_search.py, test_solver.py             ← M1, M2
    ├── test_kb_*.py                                         ← M3: chunking, retrieval, ChromaDB
    └── test_warehouse_db.py, test_mcp_server.py, test_kb_tool.py,
        test_llm_client.py, test_agent_core.py, test_run_scenarios.py   ← M4
```

Folder `data/processed/` (selain `kb_config.json`), `data/vectorstore/`, dan `data/warehouse.db` berisi keluaran yang dibuat saat program dijalankan; tidak harus tersedia di checkout awal.

## Persiapan & Instalasi

### Yang perlu disiapkan

- Python versi **3.10–3.13**.
- [Astral `uv`](https://docs.astral.sh/uv/getting-started/installation/) sudah terpasang pada `PATH`.
- Git untuk mengambil dan mengelola repository ini.

### Membangun environment

Dari root repository, jalankan:

```bash
uv venv
uv sync
```

Mengaktifkan environment (opsional):

```bash
# Windows PowerShell
.venv\Scripts\Activate.ps1

# Linux/macOS
source .venv/bin/activate
```

Milestone 3 memerlukan `chromadb`, `sentence-transformers`, dan `pypdf`, yang terpasang otomatis lewat `uv sync`. Milestone 4 menambah `fastmcp` (2.x), `google-genai`, dan `python-dotenv`. Unduhan pertama model embedding memerlukan koneksi internet.

### Konfigurasi Gemini (Milestone 4)

Agen memanggil Gemini lewat kunci API pribadi. Salin contoh konfigurasi lalu isi sendiri:

```bash
# Windows PowerShell
Copy-Item .env.example .env

# Linux/macOS
cp .env.example .env
```

| Variabel | Fungsi |
| --- | --- |
| `GEMINI_API_KEY` | Kunci API Gemini milik sendiri (wajib untuk agen dan skenario). |
| `GEMINI_MODEL` | Nama model (opsional). Kosong berarti `gemini-3.5-flash`. |

Berkas `.env` diabaikan git; jangan di-commit. Pengujian otomatis tidak memerlukan kunci karena memakai `FakeLLM`.

## Menjalankan Program

### Menjalankan Pengujian

```bash
uv run pytest tests/ -q
```

Seluruh tes (M1–M4) berjalan tanpa memanggil Gemini asli dan tanpa mengunduh model: tes memakai `FakeLLM` dan `HashingEmbedder`.

### Milestone 3: Basis Pengetahuan dan Pencarian Semantik

#### 1. Jalankan benchmark lengkap dan bangun indeks

```bash
uv run python src/kb_pipeline.py all
```

Pada eksekusi pertama, model Sentence-Transformers diunduh sehingga perlu koneksi internet. Perintah ini membandingkan model dan konfigurasi chunking menggunakan kueri dev, mengalibrasi ambang penolakan, membangun indeks ChromaDB persisten, lalu mengevaluasinya pada kueri test. Benchmark mencakup kueri literal, sinonim, ambigu, serta out-of-domain (OOD) dekat dan jauh; data test tidak digunakan untuk memilih konfigurasi.

Artefak yang dihasilkan:

- `data/processed/corpus_clean/`, `chunks.jsonl`, `ingest_report.json`, `kb_config.json`
- `data/vectorstore/` — indeks ChromaDB persisten
- `results/benchmark_results.json` — konfigurasi terpilih dan hasil evaluasi

#### 2. Cari informasi di basis pengetahuan

```bash
# Hybrid (default): menggabungkan pencarian vektor dan BM25
uv run python src/kb_pipeline.py search "suhu ruang beku"

# Pencarian vektor saja
uv run python src/kb_pipeline.py search "aturan suhu" --mode vector

# Batasi hasil dengan metadata dokumen
uv run python src/kb_pipeline.py search "aturan suhu" --kategori "Rantai Dingin"
uv run python src/kb_pipeline.py search "kode E-305" --jenis Manual --mode bm25

# Ubah jumlah hasil yang diminta (default: 3)
uv run python src/kb_pipeline.py search "prosedur barang rusak" -k 5
```

Jalankan `all` setidaknya sekali sebelum pencarian agar indeks dan konfigurasi tersedia. Perhatian: `all` menimpa `results/benchmark_results.json` beserta angka laporan M3. Repositori sudah menyertakan `data/processed/kb_config.json`, jadi untuk sekadar membangun indeks (tanpa benchmark) cukup:

```bash
uv run python src/kb_pipeline.py ingest
```

Jika cosine tertinggi di bawah ambang hasil kalibrasi, pencarian menolak kueri sebagai tidak cukup relevan dengan korpus.

Untuk membuat laporan teknis PDF berdasarkan hasil benchmark:

```bash
uv run --extra report python docs/build_report_m3.py --output Grup19-Tugas03.pdf
```

Perintah laporan membaca `results/benchmark_results.json` yang dihasilkan oleh `all`. Tanpa berkas hasil tersebut, laporan akan ditandai sebagai draf.

### Milestone 4: Agen ReAct (LLM + RAG + MCP)

Prasyarat: `uv sync`, indeks M3 sudah ada (`data/vectorstore/`; bila belum, jalankan `uv run python src/kb_pipeline.py ingest`), dan `.env` berisi `GEMINI_API_KEY`.

```bash
# 1. Bangun (ulang) basis data SQLite dari dataset JSON
uv run python src/warehouse_db.py

# 2. (Opsional) Jalankan server MCP sendiri lewat stdio untuk diperiksa
uv run python src/mcp_server.py

# 3. Tanya agen: satu pertanyaan, atau tanpa argumen untuk REPL
uv run python src/agent_cli.py "Berapa stok SKU-M003 dan di rak mana?"
uv run python src/agent_cli.py

# 4. Jalankan skenario uji S1–S7 dengan Gemini asli
uv run python scripts/run_scenarios.py                    # semua skenario
uv run python scripts/run_scenarios.py --only S2 S7       # skenario tertentu
uv run python scripts/run_scenarios.py --only S5 --model gemini-3.5-flash
```

Agen memulai server MCP sendiri sebagai proses anak lewat stdio, sehingga langkah 2 hanya untuk pemeriksaan manual. Skrip skenario memberi jeda 15 detik antar-skenario (`--delay`) dan mencoba ulang paling banyak 3 kali (jeda 30, 60, 120 detik) bila API menjawab 429 atau 503, lalu berhenti dan melaporkan skenario yang belum selesai.

Daftar skenario: S1 RAG+MCP multi-langkah, S2 jadwal vs kebijakan, S3 penolakan (di luar domain, dekat), S4 koreksi diri (bahasa informal), S5 koreksi diri (argumen salah), S6 penolakan (di luar domain, jauh), S7 koreksi diri setelah galat alat.

**Lokasi transkrip** — `results/transcripts/` (tidak dilacak git secara bawaan; transkrip final ditambahkan dengan `git add -f`):

- `S1_...` sampai `S7_...` dalam `.json` (utuh) dan `.md` (ringkas), memuat model, thought, aksi, observasi, dan jawaban.
- `RINGKASAN.md` — tabel per skenario (alat berurutan, sitasi valid, alasan berhenti, ringkasan jawaban), jumlah thought terisi, perbandingan dengan arsip, dan daftar temuan.
- `arsip_lite_prompt_lama/` dan `arsip_lite_prompt_final/` — transkrip `gemini-3.5-flash-lite` dari dua versi prompt sebelumnya, sebagai pembanding.

## Catatan Model dan Batasan

- **Model**: rancangan awal M4 memakai `gemini-2.5-flash`, tetapi untuk kunci API baru model itu dibalas **404** (*no longer available to new users*). Karena itu model bawaan adalah `gemini-3.5-flash`; ubah lewat `GEMINI_MODEL` atau `--model`. Transkrip final S1–S7 dibuat dengan `gemini-3.5-flash`, dan `gemini-3.5-flash-lite` dipakai pada dua arsip pembanding.
- **Kuota free tier**: pada kunci uji kami, batas harian sekitar 20 permintaan `generate_content` per model (angka bisa berubah). Satu skenario memakai sekitar 2–6 permintaan, sehingga menjalankan S1–S7 sekaligus dapat menghabiskan kuota; galat 429 muncul dengan waktu tunggu hingga beberapa jam. Pakai `--only` untuk membagi pekerjaan, atau kunci berbayar.
- **`buat_jadwal_shift`** dapat mengembalikan `WAKTU_HABIS` walau jadwal sebenarnya layak (mis. 5 hari, 2 slot, 32 jam); ini keterbatasan urutan nilai solver M2, bukan bukti jadwal mustahil.
- **Ambang tau** hanya sinyal; keputusan menolak ada di lapisan agen, dan pertanyaan di luar domain yang topiknya mirip dapat melewati ambang (lihat S3).
- **Perilaku model**: hasil dan temuan tiap skenario (mis. sitasi yang ditempelkan pada rekomendasi, penolakan tanpa pencarian pada S6) dicatat di `results/transcripts/RINGKASAN.md`.
- **Alat tulis** seperti `catat_pengambilan` sengaja ditunda; semua alat MCP M4 bersifat baca atau hitung.
- **Data**: kolom `biaya_rute` pada `orders.json` tidak cocok dengan UCS pada 15 dari 20 pesanan, sehingga rute selalu dihitung ulang. Meta `warehouse_layout.json` (5000 m2, 20 rak) tidak sesuai isinya (16 rak); dataset tidak diubah.
- **PDF korpus** di-checkout dengan CRLF sehingga pypdf dapat memperingatkan `startxref`; hasil ekstraksi dan indeks identik dengan M3.

## Studi Kasus

### Studi Kasus 1 — Optimasi Rute Pengambilan (M1)

Misalkan Gudang Nusantara Logistik baru saja menerima kiriman barang:

1. Barang tiba di dock penerimaan dan atributnya dicatat (dimensi, berat, kategori);
2. Sistem membentuk graf gudang berdasarkan denah lorong dan rak yang berlaku saat ini;
3. Algoritma UCS/A* mencari lintasan berbiaya (jarak/waktu) paling rendah dari dock menuju slot rak tujuan;
4. Sistem memberikan rekomendasi lokasi penyimpanan dan/atau rute pengambilan yang optimal; dan
5. Petugas atau AGV menjalankan instruksi actuator untuk menuntaskan proses put-away maupun picking.

### Studi Kasus 2 — Penjadwalan Shift Staf (M2)

Misalkan Gudang Nusantara Logistik perlu menyusun jadwal shift 5 staf untuk 5 hari kerja:

1. Manajer memasukkan daftar staf, ketersediaan, dan aturan regulasi (maks. 40 jam/minggu, larangan shift malam→pagi berturutan);
2. Sistem memodelkan masalah sebagai CSP formal (variabel, domain, batasan C1–C4);
3. AC-3 memangkas domain yang tidak konsisten sebelum pencarian dimulai;
4. Backtracking MRV+LCV menemukan jadwal shift yang memenuhi semua batasan;
5. Sistem memverifikasi setiap batasan dan menampilkan jadwal akhir yang siap dieksekusi.

### Studi Kasus 3 — Agen Mengoreksi Diri (M4)

Pengguna meminta "jadwal shift 5 hari dengan 3 staf per shift" (skenario S7):

1. Agen memanggil `buat_jadwal_shift` dengan 3 staf per shift; alat menjawab `ok: false`, `TIDAK_LAYAK` (hari Senin butuh 9 staf berbeda, hanya 7 tersedia) beserta saran mengurangi slot;
2. Agen memilih perbaikan terdekat dan mencoba ulang dengan 2 staf per shift sehingga jadwal berhasil dibuat;
3. Agen mencari kebijakan KEB-01 lewat `cari_dokumen` dan memanggil `periksa_aturan_forklift`; hasilnya 11 dari 15 shift belum memiliki operator forklift; dan
4. Jawaban menjelaskan mengapa 3 staf tidak layak, menyajikan jadwal hasil koreksi, mengutip KEB-01 dengan sitasi, dan melaporkan pelanggaran aturan forklift apa adanya.

Transkrip lengkapnya ada di `results/transcripts/S7_koreksi_diri_galat_alat.md`.

## Rencana Lanjutan

Beberapa arah pengembangan berikut masih terbuka untuk dipertimbangkan:

- Menghadirkan model prediksi permintaan (demand forecasting) untuk slotting yang adaptif;
- Mengembangkan koordinasi multi-agent bagi beberapa AGV/petugas sekaligus;
- Menambahkan penalti kongesti yang dinamis pada fungsi biaya (cost function);
- Membangun dashboard visual untuk denah gudang dan status okupansi rak;
- Menambahkan alat tulis agen (mis. `catat_pengambilan`) dengan konfirmasi pengguna; dan
- Menguji algoritma pencarian pada graf gudang berskala jauh lebih besar dan kompleks.

Daftar di atas adalah kemungkinan arah pengembangan, bukan klaim bahwa fitur tersebut sudah tersedia atau bersifat final.

## Anggota Tim

| Nama | NIM | Peran M1 | Peran M2 | Peran M3 | Peran M4 |
| --- | --- | --- | --- | --- | --- |
| Nicolas J Grace Butarbutar | 12S24038 | Search Algorithm Engineer & Repository Maintainer | CSP Solver Developer (AC-3, Backtracking MRV+LCV, Forward Checking) & Repository Maintainer | Pipeline Engineer & Repository Maintainer (Modul embedding, ChromaDB, retriever, CLI, rilis) | Agent Core Engineer (Loop ReAct `agent_core.py`, integrasi Gemini dan adaptor RAG, perekaman thought trace dan transkrip) |
| Indah Triyuni Siahaan | 12S24052 | Business Analyst & Requirements / Problem Framing | CSP Domain Modeler (Pemodelan Matematis Formal: variabel, domain, batasan C1–C4) & Business Rules Analyst | Corpus & Domain Analyst (Korpus dokumen enterprise, verifikasi proses bisnis, penyusunan kueri uji) | Scenario Testing & Evaluation (Skenario uji agen S1–S7, pemeriksaan transkrip dan perilaku agen) |
| Swasti Maristella Sihombing | 12S24030 | PEAS, Testing & System Documentation Specialist | Testing Specialist (Unit Tests, Edge Cases, Sensitivity Analysis) & System Documentation | Evaluation & Documentation Specialist (Benchmark temu balik, pengujian, analisis hasil, laporan teknis) | Environment, MCP Server, Testing & Release (Setup lingkungan, basis data SQLite, server FastMCP 9 alat dengan validasi dan galat terstruktur, pengujian skenario, README dan rilis v0.4) |

## Lisensi

Repositori ini dilisensikan di bawah **MIT License**. Ketentuan selengkapnya dapat dilihat pada berkas [LICENSE](LICENSE).

---

*Disusun untuk memenuhi rangkaian proyek terpadu mata kuliah **10S3001 - Kecerdasan Buatan**, Program Studi Sarjana Sistem Informasi, Institut Teknologi Del, Semester Gasal 2026/2027, di bawah bimbingan dosen pengampu **Samuel Indra Gunawan Situmeang**.*
