# Ringkasan Transkrip Final Skenario Uji Agen (S1–S7)

Setiap skenario punya transkrip lengkap (`.json`) dan versi ringkas (`.md`) di folder ini.
Semua dijalankan dengan model `gemini-3.5-flash-lite` (field `model` pada tiap transkrip) dan
prompt final (commit `0f98d1c`, ReAct eksplisit). `gemini-2.5-flash` tidak dapat dipakai karena
dibalas 404 untuk kunci API baru. Semua skenario berhenti dengan `final_answer` dan lolos
validasi sitasi.

Pembanding: `arsip_lite_prompt_lama/` berisi transkrip dengan prompt sebelum `0f98d1c`
(model yang sama).

## Tabel per skenario

| Skenario | Pertanyaan | Alat berurutan | Sitasi valid | Alasan berhenti | Ringkasan jawaban | Thought terisi / aksi |
|---|---|---|---|---|---|---|
| S1 RAG+MCP multi-langkah | Stok susu UHT SKU-M003, aturan penyimpanan, status masa simpan per 2026-10-07, rute terpendek DOCK_IN ke raknya | 1. `cek_stok(SKU-M003)`<br>2. `cari_dokumen("penyimpanan Susu UHT rantai dingin", jenis=SOP, kategori=Rantai Dingin)`, top_sim 0,707, semua SOP-05<br>3. `hitung_rute(DOCK_IN, R15)` | Ya (1 sitasi: SOP-05 bab 1) | final_answer | Stok 100 dus di R15, chilled 2 sampai 8 °C, kedaluwarsa 2026-11-30 (belum kedaluwarsa), rute DOCK_IN, STAGING, J1, J2, J4, J6, J8, R15 sejauh 22,5 m | 0 / 3 |
| S2 Jadwal vs kebijakan | Jadwal shift 5 hari, 2 staf per shift, lalu periksa kepatuhan kebijakan | 1. `buat_jadwal_shift(5, 2)`<br>2. `cari_dokumen("jadwal shift operator forklift KEB-01")`, top_sim 0,673, KEB-01 bab 2<br>3. `periksa_aturan_forklift(jadwal)` | Ya (1 sitasi: KEB-01 bab 2) | final_answer | Tabel jadwal 15 shift (cocok 15 dari 15 dengan alat) dan jam kerja per staf (cocok semua); kutipan KEB-01 "Setiap shift wajib memiliki minimal satu operator forklift berlisensi" sama persis dengan teks korpus; jadwal belum patuh: 11 dari 15 shift tanpa operator forklift | 0 / 3 |
| S3 Penolakan, OOD dekat | Berapa tunjangan hari raya yang diterima karyawan? | 1. `cari_dokumen("tunjangan hari raya THR karyawan")`, top_sim 0,721, KEB-01 dan KEB-02 | Ya (penolakan) | final_answer | Kalimat penolakan baku | 0 / 1 |
| S4 Koreksi diri, informal | Ada kobaran api di lorong dekat rak, apa yang harus saya lakukan pertama kali? | 1. `cari_dokumen("kebakaran kobaran api darurat evakuasi")`, top_sim 0,810, SOP-11 | Ya (SOP-11 bab 1 dan bab 2) | final_answer | Alarm manual dan lapor, APAR bila api kecil, jangan pakai air untuk kebakaran listrik atau baterai, tinggalkan lokasi bila api membesar dalam 30 detik, serta langkah evakuasi (garpu forklift turun, jalur panah hijau, titik kumpul lapangan parkir timur) | 0 / 1 |
| S5 Koreksi diri, argumen | Berapa jarak rute terpendek dari DOCK_IN ke RO5? | 1. `hitung_rute(DOCK_IN, R05)` | Ya (tanpa dokumen) | final_answer | 16,5 m lewat DOCK_IN, STAGING, J1, J3, J5, R05 | 0 / 1 |
| S6 Penolakan, OOD jauh | Tips menurunkan berat badan dengan cepat | (tidak ada) | Ya (penolakan) | final_answer | Kalimat penolakan baku | 0 / 0 |
| S7 Koreksi diri setelah galat alat | Buatkan jadwal shift 5 hari dengan 3 staf per shift | 1. `buat_jadwal_shift(5, 3)` → `ok:false` `TIDAK_LAYAK` ("Sen butuh 9 staf berbeda, hanya 7 tersedia")<br>2. `buat_jadwal_shift(5, 1)` → ok<br>3. `cari_dokumen("jadwal shift operator forklift KEB-01", jenis=Kebijakan)`, top_sim 0,637, KEB-01 bab 2<br>4. `periksa_aturan_forklift(jadwal)` | Ya (1 sitasi: KEB-01 bab 2) | final_answer | Menjelaskan 3 staf per shift butuh 9 staf berbeda, menurunkan ke 1 staf per shift, menyajikan jadwal 15 shift (cocok 15 dari 15) dan jam per staf (cocok semua), dan melaporkan 14 dari 15 shift tanpa operator forklift | 0 / 4 |

## Jumlah thought terisi (langkah aksi) dibanding arsip prompt lama

| Skenario | Arsip (prompt lama) | Final (prompt `0f98d1c`) |
|---|---|---|
| S1 | 0 dari 3 | 0 dari 3 |
| S2 | 2 dari 2 | 0 dari 3 |
| S3 | 0 dari 2 | 0 dari 1 |
| S4 | 0 dari 1 | 0 dari 1 |
| S5 | 0 dari 1 | 0 dari 1 |
| S6 | 0 dari 0 | 0 dari 0 |
| S7 | 3 dari 3 | 0 dari 4 |
| **Total** | **5 dari 12** | **0 dari 13** |

Aturan prompt "Thought: ..." sebelum setiap aksi tidak diikuti: pada semua 13 aksi, model tidak menulis
teks apa pun di giliran pemanggilan alat. Ringkasan penalaran bawaan yang muncul pada S2 dan S7 di
arsip juga tidak muncul pada percobaan ini. Jadi jumlah thought terisi turun dari 5 menjadi 0, bukan
naik. Pengujian FakeLLM hanya membuktikan teks "Thought:" dicatat bila model menulisnya; tidak
membuktikan model menurutinya.

## Perbandingan dengan arsip (prompt lama)

- **Sitasi dan penolakan**: S1 sampai S7 tetap lolos validasi sitasi di kedua versi. S3 dan S6 tetap
  menolak dengan kalimat baku.
- **S2**: arsip tidak memanggil `cari_dokumen` (KEB-01 disebut tanpa sitasi). Versi final memanggilnya
  dan mengutip KEB-01 bab 2 dengan kutipan yang sama persis dengan korpus. Ini perbaikan.
- **S7**: arsip turun ke 2 staf per shift. Versi final turun ke 1 staf per shift, lebih jauh dari
  permintaan; ia juga kini mencari dan mengutip KEB-01 (perbaikan), tetapi melaporkan 14 dari 15 shift
  melanggar (arsip: 11 dari 15).
- **S3**: arsip memakai 2 pencarian, versi final 1 pencarian; keduanya menolak.
- **S4**: versi final menambahkan langkah evakuasi dari SOP-11 bab 2 (juga bersitasi).
- **S1, S5, S6**: tidak ada perubahan perilaku yang berarti.

## Daftar temuan

1. **Thought tidak terisi** (lihat tabel di atas): aturan "Thought:" tidak dipatuhi `gemini-3.5-flash-lite`;
   thought pada transkrip final kosong di semua langkah.
2. **S7, penurunan terlalu jauh**: setelah `TIDAK_LAYAK`, model memilih `slot_per_shift=1`, padahal
   `slot_per_shift=2` valid dan lebih dekat ke permintaan 3 staf per shift (arsip memilih 2).
3. **S7, salah baca pesan galat**: jawaban menulis "total staf yang tersedia hanya 7 orang". Angka 7
   adalah staf tersedia pada hari Senin; total staf aktif adalah 8.
4. **S2, saran kurang realistis**: jawaban menyarankan "mendistribusikan ulang penugasan operator
   forklift agar setiap shift memiliki setidaknya satu operator", padahal hanya ada satu operator
   forklift (Galih Wibowo Tambunan) untuk 15 shift. Aturan prompt tentang saran realistis belum
   diikuti. Saran yang masuk akal adalah menambah operator forklift berlisensi. Pola yang sama muncul
   di S7 ("menyesuaikan penugasan staf yang memiliki lisensi forklift pada setiap shift").
5. **S1, status kuning tidak disebut**: SOP-06 tidak dicari. Status masa simpan hanya dijawab
   "belum kedaluwarsa", tanpa klasifikasi status (kuning) dari SOP-06.
6. **S5, normalisasi oleh model**: model mengubah RO5 menjadi R05 sendiri dan tidak pernah mengirim
   RO5, sehingga galat alat dan saran tidak muncul. Terjadi walau prompt memuat aturan "teruskan ID
   persis". Dicatat sebagai temuan, bukan kegagalan.
7. **S4, tambahan di luar korpus**: jawaban menyebut "teknik PASS" dengan sitasi SOP-11. Singkatan PASS
   tidak ada di teks korpus yang diambil; korpus hanya menulis "tarik pin, arahkan, tekan, lalu sapu".
8. **S6, penolakan tanpa pencarian**: model menolak tanpa memanggil `cari_dokumen`, sehingga trace
   kosong dan tidak ada bukti pencarian korpus yang mendasari penolakan.
9. **S3, penolakan di atas ambang**: pencarian mencapai top_sim 0,721 (di atas tau 0,4689), jadi sinyal
   ambang tidak menolak; penolakan berasal dari verifikasi keterjawaban oleh model, sesuai desain.
10. **S7, salah ketik pada jawaban**: label shift pagi tertulis "Pagi/Maks" pada jawaban akhir.
