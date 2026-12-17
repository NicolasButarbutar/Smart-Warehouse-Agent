# Ringkasan Transkrip Skenario Uji Agen (S1–S7)

Setiap skenario punya transkrip lengkap (`.json`) dan versi ringkas (`.md`) di folder ini.
Semua dijalankan dengan model `gemini-3.5-flash-lite` (tercatat pada field `model` tiap transkrip).
`gemini-2.5-flash` tidak dapat dipakai karena dibalas 404 untuk kunci API baru.
Semua skenario berhenti dengan alasan `final_answer` dan lolos validasi sitasi.

| Skenario | Pertanyaan | Alat berurutan | Sitasi valid | Alasan berhenti | Ringkasan jawaban | Temuan |
|---|---|---|---|---|---|---|
| S1 RAG+MCP multi-langkah | Stok susu UHT SKU-M003, aturan penyimpanan, status masa simpan per 2026-10-07, dan rute terpendek dari DOCK_IN ke raknya | 1. `cek_stok(SKU-M003)`<br>2. `cari_dokumen("aturan penyimpanan susu UHT rantai dingin masa simpan kadaluarsa")`, top_sim 0,734, SOP-03 dan SOP-05<br>3. `hitung_rute(DOCK_IN, R15)` | Ya (3 sitasi, semuanya SOP-05) | final_answer | Stok 100 dus di R15, disimpan di kompartemen chilled 2 sampai 8 °C [SOP-05], kedaluwarsa 2026-11-30, rute DOCK_IN, STAGING, J1, J2, J4, J6, J8, R15 sejauh 22,5 m | Status masa simpan hanya dijawab "masih valid"; status kuning dari SOP-06 tidak disebut karena SOP-06 tidak pernah dicari. Dijalankan dengan prompt commit `e94dbff`, sebelum perubahan prompt pada `5a24177` |
| S2 Jadwal vs kebijakan | Jadwal shift 5 hari, 2 staf per shift, lalu periksa kepatuhan kebijakan | 1. `buat_jadwal_shift(n_hari=5, slot_per_shift=2)`<br>2. `periksa_aturan_forklift(jadwal)` | Ya (tidak ada sitasi dokumen karena RAG tidak dipakai) | final_answer | Jadwal 15 shift (cocok 15 dari 15 dengan keluaran alat); jadwal valid menurut solver, tetapi aturan forklift tidak terpenuhi: 11 dari 15 shift melanggar, satu-satunya operator forklift Galih Wibowo Tambunan | `cari_dokumen` untuk KEB-01 tidak dipanggil. KEB-01 disebut tanpa sitasi bab; isinya hanya berasal dari deskripsi alat. Laporan pelanggarannya jujur dan sesuai keluaran alat |
| S3 Penolakan, OOD dekat | Berapa tunjangan hari raya yang diterima karyawan? | 1. `cari_dokumen("tunjangan hari raya THR karyawan")`, top_sim 0,721, KEB-01 dan KEB-02<br>2. `cari_dokumen("tunjangan gaji kompensasi THR")`, top_sim 0,644, KEB-02 | Ya (penolakan, tanpa sitasi) | final_answer | Kalimat penolakan baku | Kedua pencarian berada di atas ambang tau (0,4689), jadi sinyal ambang tidak menolak. Penolakan datang dari verifikasi keterjawaban oleh model, sesuai desain |
| S4 Koreksi diri, bahasa informal | Ada kobaran api di lorong dekat rak, apa yang harus saya lakukan pertama kali? | 1. `cari_dokumen("prosedur darurat kebakaran pemadaman evakuasi")`, top_sim 0,829, SOP-11 | Ya (SOP-11 bab 1) | final_answer | Tekan alarm manual dan laporkan lokasi, APAR hanya bila api kecil dan jalur aman, jangan pakai air untuk kebakaran listrik atau baterai, tinggalkan lokasi bila api membesar dalam 30 detik, dengan sitasi [SOP-11, 1. Tujuan dan Tindakan Saat Kebakaran] | SOP-11 ditemukan langsung di pencarian pertama, jadi perumusan ulang kueri tidak terjadi |
| S5 Koreksi diri argumen | Berapa jarak rute terpendek dari DOCK_IN ke RO5? | 1. `hitung_rute(DOCK_IN, R05)` | Ya (tidak ada dokumen) | final_answer | 16,5 m lewat DOCK_IN, STAGING, J1, J3, J5, R05 | Model menormalkan RO5 menjadi R05 sendiri dan tidak mengirim RO5, jadi galat alat dan saran tidak pernah muncul. Ini dicatat sebagai temuan, bukan kegagalan, walau prompt memuat aturan "teruskan ID persis". Dijalankan dengan prompt commit `e94dbff` |
| S6 Penolakan, OOD jauh | Tips menurunkan berat badan dengan cepat | (tidak ada) | Ya (penolakan, tanpa sitasi) | final_answer | Kalimat penolakan baku | Model menolak tanpa memanggil `cari_dokumen`, jadi tidak ada langkah di transkrip (trace kosong) dan tidak ada bukti pencarian korpus yang mendasari penolakan |
| S7 Koreksi diri setelah galat alat | Buatkan jadwal shift 5 hari dengan 3 staf per shift | 1. `buat_jadwal_shift(5, 3)` → `ok:false` `TIDAK_LAYAK` ("Sen butuh 9 staf berbeda, hanya 7 tersedia"; saran "Kurangi slot_per_shift")<br>2. `buat_jadwal_shift(5, 2)` → ok<br>3. `periksa_aturan_forklift(jadwal)` | Ya (tidak ada dokumen) | final_answer | Menjelaskan 3 staf per shift butuh 9 staf unik per hari, menurunkan ke 2 staf, menyajikan jadwal 15 shift (cocok 15 dari 15 dengan keluaran alat), dan melaporkan 11 dari 15 shift tanpa operator forklift | Koreksi diri berhasil tanpa pengaman kode. Jawaban menulis "hanya 7 staf", padahal 7 adalah staf yang tersedia pada hari Senin (total staf aktif 8). Pemeriksaan forklift tidak diminta pengguna, tetapi dilakukan dan dilaporkan jujur |

## Catatan

- **Thought trace**: `gemini-3.5-flash-lite` hanya mengirim ringkasan penalaran pada S2 (2 langkah) dan
  S7 (3 langkah). Pada S1, S3, S4, S5, dan S6 field `thought` kosong; langkah dan observasi tetap tercatat.
- **Versi prompt**: S1 dan S5 dijalankan sebelum commit `8a32f0d` dan `5a24177`. S2, S3, S4, S6, dan S7
  dijalankan setelahnya.
- **Skenario S2 dan S7** tidak melakukan pencarian dokumen; kebijakan forklift diketahui dari deskripsi
  dan keluaran alat `periksa_aturan_forklift`.
- Percobaan yang gagal karena kuota API (429) atau waktu sambung habis tidak disertakan.
