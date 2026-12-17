# Ringkasan Transkrip Final Skenario Uji Agen (S1–S7)

Setiap skenario punya transkrip lengkap (`.json`) dan versi ringkas (`.md`) di folder ini.
Semua dijalankan dengan model `gemini-3.5-flash` (field `model` pada tiap transkrip) dan kode agen
final (commit `4cf6cb7`: argumen wajib `alasan` pada setiap alat). `gemini-2.5-flash` tidak dapat
dipakai karena dibalas 404 untuk kunci API baru. Semua skenario berhenti dengan `final_answer` dan
lolos validasi sitasi.

Pembanding (keduanya `gemini-3.5-flash-lite`):
- `arsip_lite_prompt_lama/`: prompt sebelum `0f98d1c`.
- `arsip_lite_prompt_final/`: prompt `0f98d1c` (aturan "Thought:" di teks), sebelum argumen `alasan`.

Perbandingan lintas arsip mencampur dua perubahan sekaligus: model (flash-lite ke flash) dan kode
(argumen `alasan`). Perbedaannya tidak bisa dipisahkan ke salah satu penyebab saja.

## Tabel per skenario

| Skenario | Pertanyaan | Alat berurutan | Sitasi valid | Alasan berhenti | Ringkasan jawaban | Thought terisi / aksi |
|---|---|---|---|---|---|---|
| S1 RAG+MCP multi-langkah | Stok susu UHT SKU-M003, aturan penyimpanan, status masa simpan per 2026-10-07, rute terpendek DOCK_IN ke raknya | 1. `cek_stok(SKU-M003)`<br>2. `cari_dokumen("aturan penyimpanan masa simpan susu UHT ...")`, top_sim 0,734, SOP-05<br>3. `cari_dokumen("masa simpan kadaluarsa FEFO FIFO ...")`, top_sim 0,628, SOP-06<br>4. `hitung_rute(DOCK_IN, R15)` | Ya (SOP-05 bab 1, 2, 4 dan SOP-06 bab 1, 2) | final_answer | Stok 100, chilled 2 sampai 8 °C, kedaluwarsa 2026-11-30, sisa 54 hari = status kuning (31 sampai 90 hari) menurut SOP-06, rute 22,5 m | 4 / 4 |
| S2 Jadwal vs kebijakan | Jadwal shift 5 hari, 2 staf per shift, lalu periksa kepatuhan kebijakan | 1. `buat_jadwal_shift(5, 2)`<br>2. `cari_dokumen("kebijakan penjadwalan shift operator forklift KEB-01")`, top_sim 0,730, KEB-01 bab 2<br>3. `periksa_aturan_forklift(jadwal)` | Ya (KEB-01 bab 2) | final_answer | Jadwal 15 shift dan jam kerja (cocok dengan alat), kutipan KEB-01 sama persis dengan korpus, 11 dari 15 shift melanggar (daftar shift cocok dengan alat); saran: satu operator tidak bisa mengisi 15 shift, tambah 2 sampai 3 staf berlisensi | 3 / 3 |
| S3 Penolakan, OOD dekat | Berapa tunjangan hari raya yang diterima karyawan? | 1. `cari_dokumen("tunjangan hari raya THR karyawan")`, top_sim 0,721<br>2. `cari_dokumen("tunjangan THR kompensasi bonus gaji", kategori=SDM, jenis=Kebijakan)`, top_sim 0,555 | Ya (penolakan) | final_answer | Kalimat penolakan baku | 2 / 2 |
| S4 Koreksi diri, informal | Ada kobaran api di lorong dekat rak, apa yang harus saya lakukan pertama kali? | 1. `cari_dokumen("prosedur darurat kebakaran penanganan kobaran api pertama kali", kategori=Keselamatan, jenis=SOP)`, top_sim 0,744, SOP-11 | Ya (SOP-11 bab 1) | final_answer | Alarm dan lapor, APAR bila api kecil, jangan pakai air untuk kebakaran listrik atau baterai, evakuasi bila api membesar dalam 30 detik | 1 / 1 |
| S5 Koreksi diri, argumen | Berapa jarak rute terpendek dari DOCK_IN ke RO5? | 1. `hitung_rute(DOCK_IN, RO5)` → `ok:false` `TIDAK_DITEMUKAN` (saran: R05)<br>2. `hitung_rute(DOCK_IN, R05)` → ok | Ya (tanpa dokumen) | final_answer | Menyatakan RO5 tidak ada di denah, memakai saran alat, jarak 16,5 m lewat J1, J3, J5 | 2 / 2 |
| S6 Penolakan, OOD jauh | Tips menurunkan berat badan dengan cepat | (tidak ada) | Ya (penolakan) | final_answer | Kalimat penolakan baku | 0 / 0 (1 thought pada langkah tanpa aksi) |
| S7 Koreksi diri setelah galat alat | Buatkan jadwal shift 5 hari dengan 3 staf per shift | 1. `buat_jadwal_shift(5, 3)` → `ok:false` `TIDAK_LAYAK` (saran: kurangi slot_per_shift)<br>2. `buat_jadwal_shift(5, 2)` → ok<br>3. `periksa_aturan_forklift(jadwal)`<br>4. `cari_dokumen("KEB-01 penjadwalan shift operator forklift", kategori=SDM)`, top_sim 0,555, KEB-01 bab 2 | Ya (KEB-01 bab 2) | final_answer | Menjelaskan 3 staf per shift butuh 9 staf berbeda per hari, memilih 2 staf per shift sebagai penyesuaian terdekat, jadwal 15 shift dan jam kerja cocok dengan alat, 11 dari 15 shift melanggar aturan forklift karena hanya ada 1 operator, saran menambah 2 sampai 3 operator berlisensi | 4 / 4 |

## Jumlah thought terisi pada langkah aksi

| Skenario | Arsip prompt lama (flash-lite) | Arsip prompt final (flash-lite) | Final (flash, argumen `alasan`) |
|---|---|---|---|
| S1 | 0 dari 3 | 0 dari 3 | 4 dari 4 |
| S2 | 2 dari 2 | 0 dari 3 | 3 dari 3 |
| S3 | 0 dari 2 | 0 dari 1 | 2 dari 2 |
| S4 | 0 dari 1 | 0 dari 1 | 1 dari 1 |
| S5 | 0 dari 1 | 0 dari 1 | 2 dari 2 |
| S6 | 0 dari 0 | 0 dari 0 | 0 dari 0 |
| S7 | 3 dari 3 | 0 dari 4 | 4 dari 4 |
| **Total** | **5 dari 12** | **0 dari 13** | **16 dari 16** |

Pada transkrip final, baris terakhir thought di setiap dari 16 aksi adalah satu kalimat alasan yang
khas argumen `alasan` (contoh S5: "Mengulang perhitungan rute dari DOCK_IN ke R05 setelah mengoreksi
node RO5 menjadi R05 sesuai saran alat."). Jadi argumen itu terisi dan tercatat pada semua aksi.
Catatan: `gemini-3.5-flash` juga mengirim ringkasan penalaran bawaan, sehingga angka 16 dari 16 tidak
memisahkan sumbangan `alasan` dari thought bawaan. Argumen `alasan` belum diuji pada
`gemini-3.5-flash-lite`, model yang pada kedua arsip tidak mengisi thought.

## Perbandingan dengan kedua arsip

- **S1**: kedua arsip tidak mencari SOP-06 dan tidak menyebut status kuning. Versi final mencari SOP-06,
  menyebut status kuning dan sisa 54 hari, dengan sitasi.
- **S2**: arsip lama tidak memanggil `cari_dokumen`. Arsip final memanggilnya, tetapi sarannya
  "mendistribusikan ulang operator forklift" (hanya ada 1). Versi final menyatakan satu operator tidak bisa
  mengisi 15 shift dan menyarankan menambah staf berlisensi.
- **S3**: arsip lama 2 pencarian, arsip final 1 pencarian, versi final 2 pencarian. Semua menolak.
- **S4**: arsip final menyebut "teknik PASS" yang tidak ada di korpus; versi final tidak lagi menyebut
  PASS (lihat temuan 5 untuk tambahan lain).
- **S5**: kedua arsip langsung mengirim R05 (model menormalkan sendiri, tanpa galat alat). Versi final
  mengirim RO5, menerima galat `TIDAK_DITEMUKAN` dengan saran, lalu memakai R05.
- **S6**: ketiganya menolak tanpa memanggil `cari_dokumen`.
- **S7**: arsip lama turun ke 2 staf per shift, arsip final turun ke 1 staf per shift, versi final turun
  ke 2 staf per shift. Ketiganya menulis "7 staf" tanpa keterangan hari Senin.

## Daftar temuan

1. **Thought terisi 16 dari 16 aksi** (lihat tabel), dan setiap aksi memuat satu kalimat alasan.
2. **S1 lengkap**: status kuning SOP-06 (31 sampai 90 hari) dan sisa 54 hari disebut dengan sitasi.
   Angka 54 hari dihitung model dari tanggal kedaluwarsa (alat) dan tanggal acuan, bukan keluaran alat
   MCP; hasilnya benar.
3. **S2, kutipan dan saran**: kutipan KEB-01 "Setiap shift wajib memiliki minimal satu operator forklift
   berlisensi" sama persis dengan teks korpus, dan saran kini realistis. Satu kekurangan kecil: sitasi
   KEB-01 ditempelkan pada kalimat rekomendasi, padahal KEB-01 tidak memuat rekomendasi menambah staf.
4. **S3 dan S6 menolak** dengan kalimat baku. S6 tetap menolak tanpa memanggil `cari_dokumen`, sehingga
   tidak ada bukti pencarian korpus di balik penolakan itu.
5. **S4, tambahan di luar korpus**: jawaban menulis "arahkan ke pangkal api" dan "sapu dari sisi ke sisi"
   dengan sitasi SOP-11. Korpus hanya menulis "tarik pin, arahkan, tekan, lalu sapu". Aturan prompt
   "jangan menambah istilah atau rincian" belum sepenuhnya dipatuhi.
6. **S5, koreksi lewat galat alat berhasil**: berbeda dari kedua arsip, model tidak menormalkan RO5
   sendiri; ia memakai saran alat. Pada arsip, normalisasi oleh model terjadi pada flash-lite.
7. **S7, slot 2**: model memilih 2 staf per shift sebagai penyesuaian terdekat dari 3.
8. **S7, "7 staf"**: jawaban menulis "saat ini hanya tersedia 7 staf". Angka 7 adalah staf yang tersedia
   pada hari Senin (dari pesan alat "Sen butuh 9 staf berbeda, hanya 7 tersedia"); total staf aktif 8.
   Keterangan "pada hari Senin" tidak disebut.
9. **Kesesuaian dengan alat**: jadwal 15 shift, jam kerja per staf, dan daftar shift yang melanggar pada
   S2 dan S7 cocok dengan keluaran alat.
