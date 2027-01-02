# Hasil Pengukuran Latensi

Model: gemini-3.5-flash-lite. Status: **selesai**. Diperbarui: 2026-12-31T08:59:17.981134+00:00.
Kueri selesai 14 dari 14; galat 0; terhenti kuota 0.

Persentil memakai interpolasi linear. Dengan sampel sedikit, p95 mendekati nilai maksimum dan perlu dibaca dengan hati-hati. Kueri yang tidak selesai tidak ikut dihitung.

## Durasi (ms)

| Komponen | n | Rata-rata | p50 | p95 | Maks |
| --- | --- | --- | --- | --- | --- |
| **end-to-end** | 14 | 8 586 | 6 976 | 18 642 | 22 445 |
| llm | 32 | 3 620 | 3 716 | 5 686 | 6 485 |
| retrieval | 8 | 140 | 66 | 464 | 665 |
| mcp | 13 | 207 | 11 | 1 039 | 2 432 |
| mcp:buat_jadwal_shift | 2 | 31 | 31 | 42 | 43 |
| mcp:cek_stok | 3 | 48 | 27 | 103 | 111 |
| mcp:daftar_item_rak | 1 | 11 | 11 | 11 | 11 |
| mcp:hitung_rute | 3 | 815 | 8 | 2 190 | 2 432 |
| mcp:periksa_aturan_forklift | 4 | 8 | 10 | 12 | 12 |

## Token dan biaya

Rata-rata token per kueri: masuk 9 842.1, keluar 404.9, berpikir 0.0.
Estimasi biaya: rata-rata USD 0.003965 per kueri, total USD 0.055507. Tarif per 1 juta token: masuk 0.3, keluar (termasuk berpikir) 2.5; sumber https://ai.google.dev/gemini-api/docs/pricing (Standard, berbayar), dibaca 2026-12-31. Periksa ulang tarif sebelum dijadikan acuan.

## Per kueri

| ID | Kategori | Status | Total (ms) | Langkah | Alat | Token masuk/keluar/berpikir |
| --- | --- | --- | --- | --- | --- | --- |
| L01 | stok | selesai | 10 743 | 1 | cek_stok | 7182/101/0 |
| L02 | stok | selesai | 8 202 | 1 | cek_stok | 7156/79/0 |
| L03 | stok | selesai | 6 778 | 1 | daftar_item_rak | 7241/259/0 |
| L04 | rute | selesai | 6 894 | 1 | hitung_rute | 7176/157/0 |
| L05 | rute | selesai | 7 793 | 1 | hitung_rute | 7144/100/0 |
| L06 | rute | selesai | 2 683 | 1 | hitung_rute | 7154/129/0 |
| L07 | sop | selesai | 9 314 | 1 | cari_dokumen | 7997/434/0 |
| L08 | sop | selesai | 6 662 | 1 | cari_dokumen | 7997/227/0 |
| L09 | sop | selesai | 6 120 | 1 | cari_dokumen | 7994/463/0 |
| L10 | jadwal | selesai | 16 594 | 4 | cari_dokumen, buat_jadwal_shift, periksa_aturan_forklift | 21876/737/0 |
| L11 | campuran | selesai | 7 059 | 2 | cek_stok, cari_dokumen | 8206/292/0 |
| L12 | campuran | selesai | 22 445 | 5 | cari_dokumen, buat_jadwal_shift, periksa_aturan_forklift | 29103/2588/0 |
| L13 | ood | selesai | 4 400 | 1 | cari_dokumen | 8060/83/0 |
| L14 | ood | selesai | 4 516 | - | - | 3504/19/0 |
