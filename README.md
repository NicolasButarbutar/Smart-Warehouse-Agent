# Smart Warehouse Management Agent (Kelompok 19)

Asisten cerdas operasional dan kebijakan gudang berbasis **ReAct Agent**, **RAG (ChromaDB + BM25)**, **MCP Server (SQLite, UCS/A*, CSP)**, dan **Dashboard Web Gradio** (Milestone 5).

Video demo: (menyusul)

---

## Ringkasan Milestone 5

- **Dashboard Web Gradio (`app.py`)**: antarmuka chat multi-turn dengan streaming jawaban langsung (`answer_delta` → `answer_checking` → `answer_final`).
- **Accordion Jejak Berpikir**: menampilkan alasan, alat yang dipanggil, argumen, serta status/durasi tiap langkah.
- **Sitasi `[n]` Interaktif & Panel Sumber Dokumen**: klik penanda `[n]` di jawaban untuk berpindah ke tab Sumber Dokumen dan menyorot kartu sumber terkait; hover/focus menampilkan tooltip judul dan bab.
- **Status Sistem & Statistik Alat**: memantau status MCP, basis pengetahuan, mode LLM, dan jumlah panggilan/durasi per alat secara berkala.
- **Kontrol Pengguna**: tombol `Stop` (membatalkan giliran aktif), `Ulangi`, `Percakapan baru`, serta pilihan mode **Gemini** atau **Demo** (`FakeLLM`).

---

## Prasyarat

- **Python 3.12**
- **uv** (`pip install uv` atau installer resmi `uv`)
- **Koneksi internet** saat setup pertama (mengunduh paket Python dan model embedding ±1 GB)

---

## Cara Menjalankan dari Clone Baru

Jalankan langkah berikut secara berurutan:

1. **Clone repositori dan pindah ke branch `milestone-5`**:
   ```bash
   git clone https://github.com/NicolasButarbutar/Smart-Warehouse-Agent.git
   cd Smart-Warehouse-Agent
   git checkout milestone-5
   ```

2. **Pasang dependensi**:
   ```bash
   uv sync
   ```

3. **Siapkan kunci API (opsional)**:
   Salin `.env.example` menjadi `.env`, lalu isi `GEMINI_API_KEY`:
   ```bash
   cp .env.example .env
   ```
   - `GEMINI_MODEL` bersifat opsional (bawaan `gemini-3.5-flash` / sesuai konfigurasi `.env`).
   - Jika `GEMINI_API_KEY` tidak diisi, aplikasi otomatis berjalan dalam **mode Demo** (`FakeLLM`).

4. **Bangun basis pengetahuan (WAJIB, sekali saja)**:
   ```bash
   uv run python src/kb_pipeline.py ingest
   ```
   - Memakan waktu sekitar **5–15 menit** pada pemakaian pertama karena mengunduh model embedding (±1 GB).
   - Peringatan `incorrect startxref` dari pembaca PDF boleh diabaikan.
   - Proses berhasil bila muncul ringkasan: `18 dokumen -> 245 vektor`.
   - Jangan gunakan perintah `all` karena menjalankan ulang eksperimen penuh.

5. **Basis data operasional (`data/warehouse.db`)**:
   `data/warehouse.db` dibuat/diinisialisasi otomatis oleh `warehouse_db.py` saat `mcp_server.py` dijalankan (tidak perlu perintah terpisah).

6. **Jalankan dashboard web**:
   ```bash
   uv run python app.py
   ```
   Opsi tambahan:
   - `--demo` : memaksa mode Demo tanpa memanggil Gemini
   - `--port 7865` : mengganti port (bawaan `7860`, atau lewat ENV `SWA_PORT`)

   Buka `http://127.0.0.1:7860` di browser dan tunggu hingga lencana status berubah menjadi **Siap** (pemuatan pertama dapat memakan waktu 1–3 menit).
   Gunakan `?__theme=light` atau `?__theme=dark` di akhir URL untuk memaksa tema terang/gelap.

---

## Contoh Pertanyaan

- *Cek stok*: `Berapa stok SKU-M003 saat ini di gudang?`
- *Rute gudang*: `Berikan rute terpendek dari DOCK_IN ke R15.`
- *Shift & forklift*: `Apakah jadwal shift saat ini sudah patuh terhadap aturan operator forklift?`
- *Aturan rantai dingin*: `Apa aturan suhu untuk penyimpanan barang rantai dingin?`
- *Lanjutan multi-turn*: `Kalau barang itu stoknya habis, apa prosedurnya?`
- *Di luar domain*: `Berapa besaran tunjangan hari raya (THR) karyawan gudang?`

---

## Arsitektur Singkat

```text
Gradio UI (app.py, src/ui/)
   │
   ▼
AgentRuntime (src/agent_runtime.py: thread + event loop persisten)
   │
   ▼
ReAct Agent (src/agent_core.py: Gemini / FakeLLM)
   ├──► Alat MCP stdio (src/mcp_server.py: SQLite, UCS/A*, CSP)
   └──► cari_dokumen (src/kb_tool.py: ChromaDB + BM25 hybrid)
```

---

## Pemecahan Masalah

- **`Basis Pengetahuan: Galat (0 dok)`**: jalankan `uv run python src/kb_pipeline.py ingest` terlebih dahulu.
- **Kuota habis / `429`**: tunggu hingga kuota API pulih atau jalankan dengan `--demo`.
- **Jawaban Gemini lambat atau berakhir "Layanan terlalu lama merespons"**: pada pengukuran `scripts/cek_latensi.py`, jalur *streaming* Gemini Flash menunggu sekitar 2 menit di server Google untuk jawaban satu kata, sedangkan jalur biasa sekitar 5 detik (satu sampel per jalur), jadi penyebabnya bukan lama berpikir. Terminal mencatat durasi tiap permintaan (`swa: llm model=... cara=... total=...`). Bawaan aplikasi tetap berpikir singkat (`low`). Lewat `.env` atau environment dapat diatur:
  - `GEMINI_THINKING_LEVEL` = `minimal` / `low` / `medium` / `high` (makin tinggi makin lambat);
  - `GEMINI_THINKING_BUDGET` = jumlah token berpikir, dipakai bila `GEMINI_THINKING_LEVEL` kosong.

  Jalankan ulang aplikasi setelah mengubahnya. Bila tetap lambat, periksa koneksi internet atau jalankan dengan `--demo`.
- **Streaming lambat (jalur cadangan)**: secara bawaan jawaban diminta lewat *streaming*. Bila potongan pertama belum datang dalam 20 detik, permintaan yang sama diulang tanpa *streaming* dan teksnya tetap ditampilkan bertahap; jejak berpikir mencatat "Jawaban lewat jalur cadangan karena streaming lambat", dan panel Status Sistem menghitungnya. Pengulangan itu memakai **satu permintaan kuota tambahan**. Pengaturan lewat `.env` atau environment:
  - `GEMINI_STREAM` = `auto` (bawaan, dengan cadangan) / `on` (*streaming* saja) / `off` (tanpa *streaming*; paling hemat bila *streaming* selalu lambat);
  - `GEMINI_BATAS_CHUNK_PERTAMA_DETIK` = batas tunggu potongan pertama (bawaan `20`). *Stream* yang sudah mulai mengalir tidak dipotong.
- **Model Flash lambat**: isi `GEMINI_MODEL=gemini-3.5-flash-lite` lalu jalankan ulang. Pada pengukuran satu sampel, model ini menjawab sekitar 3 detik; ketepatan pemanggilan alatnya belum diuji sebanyak Flash.
- **Startup lambat di laptop RAM kecil**: tunggu lencana `Siap` (1–3 menit) dan tutup aplikasi berat lain.
- **Port sudah terpakai**: jalankan dengan `--port 7865` (atau port lain yang kosong).
- **`failed to hardlink file ... incompatible hardlinks (os error 396)`** (folder proyek di OneDrive): sudah diatasi dengan `link-mode = "copy"` di `pyproject.toml`. Bila masih muncul, jalankan di PowerShell:
  ```powershell
  $env:UV_LINK_MODE = "copy"
  uv sync
  ```
- **`Failed to uninstall ... missing RECORD`** setelah galat hardlink di atas: tidak berbahaya. Untuk membersihkannya, hapus folder `.venv` lalu jalankan `uv sync` lagi.

---

## Menjalankan Tes

```bash
uv run pytest tests/
```
Saat ini terdapat **472 tes** yang mencakup validasi data, algoritma rute/penjadwalan, basis pengetahuan, server MCP, inti agen ReAct, runtime, pemformatan UI, dan antarmuka Gradio.

---

## Struktur Folder Ringkas

```text
├── app.py                  # Titik masuk dashboard Gradio
├── pyproject.toml          # Konfigurasi proyek (versi 0.5.0)
├── src/
│   ├── agent_core.py       # Loop ReAct, validasi sitasi, transkrip
│   ├── agent_runtime.py    # Runtime persisten MCP + KB + mode demo
│   ├── agent_cli.py        # Antarmuka CLI & penyimpan transkrip
│   ├── kb_tool.py          # Adaptor RAG hybrid
│   ├── llm_client.py       # Pembungkus Gemini & FakeLLM
│   ├── mcp_server.py       # Server alat gudang (FastMCP)
│   └── ui/                 # Pemformatan murni, tema, dan builder Gradio
└── tests/                  # Suite pengujian otomatis
```

---

## Peran Anggota (Kelompok 19)

- **Nicolas J Grace Butarbutar**: Orkestrasi agen ReAct, integrasi MCP & RAG, serta dashboard Gradio.
- **Indah Triyuni Siahaan**: Basis data gudang, algoritma pencarian rute (UCS/A*), dan optimasi penjadwalan (CSP).
- **Swasti Maristella Sihombing**: Pipeline basis pengetahuan (preprocessing, chunking, ChromaDB + BM25), evaluasi, dan runtime agen.
