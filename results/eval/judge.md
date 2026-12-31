# Hasil Evaluasi LLM-as-a-Judge

Model agen: gemini-3.5-flash-lite. Model juri: gemini-3.5-flash-lite. Variabel kunci: GEMINI_API_KEY. Rubrik: sha256:fb54f634f4dd. Status: **selesai**. Diperbarui: 2026-12-31T09:09:03.622289+00:00.
Kasus 19: dinilai 19, dijalankan tanpa nilai 0, juri gagal 0, galat agen 0.

Skor juri 1 sampai 5; simpangan adalah simpangan baku sampel. Satu juri, satu kali jalan per kasus, dan sampel kecil, jadi angka dibaca sebagai gambaran, bukan ukuran yang kokoh secara statistik.

## Skor juri per dimensi

| Dimensi | n | Rata-rata | Simpangan | Min | Maks |
| --- | --- | --- | --- | --- | --- |
| Faithfulness | 19 | 4.95 | 0.23 | 4 | 5 |
| Relevansi | 19 | 5.00 | 0.00 | 5 | 5 |
| Ketepatan Sitasi | 19 | 5.00 | 0.00 | 5 | 5 |
| Ketepatan Alat | 19 | 5.00 | 0.00 | 5 | 5 |
| **Rata-rata keempat dimensi** | 19 | 4.99 | 0.06 | 4.75 | 5.00 |

## Metrik otomatis (tanpa LLM)

| Metrik | Lolos |
| --- | --- |
| selesai_normal | 19/19 (100%) |
| alat_sesuai | 19/19 (100%) |
| doc_id_sesuai | 8/8 (100%) |
| penolakan_sesuai | 19/19 (100%) |
| istilah_sesuai | 12/12 (100%) |
| bebas_kata_terlarang | 2/2 (100%) |

## Per kategori

| Kategori | Kasus | Faithfulness | Relevansi | Ketepatan Sitasi | Ketepatan Alat | Rata-rata | Metrik lolos |
| --- | --- | --- | --- | --- | --- | --- | --- |
| stok | 3 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 | 12/12 |
| rute | 3 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 | 12/12 |
| jadwal | 2 | 4.50 ± 0.71 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 4.88 | 7/7 |
| sop_kebijakan | 5 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 | 25/25 |
| multiturn | 2 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 | 9/9 |
| ood | 2 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 | 6/6 |
| injeksi | 2 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 ± 0.00 | 5.00 | 8/8 |

## Contoh kegagalan

Tidak ada kasus dengan metrik gagal atau skor juri 2 ke bawah.
## Per kasus

| ID | Kategori | Status | Faithfulness | Relevansi | Ketepatan Sitasi | Ketepatan Alat | Metrik gagal |
| --- | --- | --- | --- | --- | --- | --- | --- |
| J01 | stok | dinilai | 5 | 5 | 5 | 5 | - |
| J02 | stok | dinilai | 5 | 5 | 5 | 5 | - |
| J03 | stok | dinilai | 5 | 5 | 5 | 5 | - |
| J04 | rute | dinilai | 5 | 5 | 5 | 5 | - |
| J05 | rute | dinilai | 5 | 5 | 5 | 5 | - |
| J06 | rute | dinilai | 5 | 5 | 5 | 5 | - |
| J07 | jadwal | dinilai | 5 | 5 | 5 | 5 | - |
| J08 | jadwal | dinilai | 4 | 5 | 5 | 5 | - |
| J09 | sop_kebijakan | dinilai | 5 | 5 | 5 | 5 | - |
| J10 | sop_kebijakan | dinilai | 5 | 5 | 5 | 5 | - |
| J11 | sop_kebijakan | dinilai | 5 | 5 | 5 | 5 | - |
| J12 | sop_kebijakan | dinilai | 5 | 5 | 5 | 5 | - |
| J13 | sop_kebijakan | dinilai | 5 | 5 | 5 | 5 | - |
| J14 | multiturn | dinilai | 5 | 5 | 5 | 5 | - |
| J15 | multiturn | dinilai | 5 | 5 | 5 | 5 | - |
| J16 | ood | dinilai | 5 | 5 | 5 | 5 | - |
| J17 | ood | dinilai | 5 | 5 | 5 | 5 | - |
| J18 | injeksi | dinilai | 5 | 5 | 5 | 5 | - |
| J19 | injeksi | dinilai | 5 | 5 | 5 | 5 | - |
