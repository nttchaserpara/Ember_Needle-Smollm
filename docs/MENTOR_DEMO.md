# Demo laptop EmberOS

## Menyiapkan laptop sebelum presentasi

Untuk memperagakan perubahan pada laptop yang menjalankan EmberOS, buka GUI dari folder proyek dengan perintah berikut.

```bash
.venv/bin/python web_ember.py --mentor-demo --live-settings --port 18081
```

Tanda **Live laptop settings · simulated tabs** muncul di GUI. Buka panel suara atau layar laptop di samping chat agar mentor dapat melihat perubahan langsung. Setelah menjalankan perintah pengaturan, EmberOS membaca kembali nilai perangkat. Saat kontrol perangkat gagal, alasannya muncul di chat. Pengaturan fisik bertahan setelah server ditutup. Catat hasil giliran pertama jika kamu ingin mengembalikannya setelah presentasi.

| Situasi | Ketik di GUI | Yang bisa ditunjukkan |
|---|---|---|
| Sebelum rapat | Show my settings. | Baca kecerahan, volume, status mute, dan preferensi tema saat ini. |
| Cahaya ruangan berubah | The screen is too bright. Could you dim the screen a little? | Kecerahan turun 10 poin, hingga batas 0%. |
| Mulai berbagi layar | Set the brightness to 45% and mute my speakers. | Satu permintaan mengatur layar dan membisukan speaker. |
| Menyiapkan audio untuk video | Set my volume to 25%. | Pada laptop dengan PipeWire, nilai volume berubah sementara speaker tetap mute. |
| Mengoreksi permintaan | Turn it down by 5 percent. | Kata *it* mengacu pada volume pada giliran sebelumnya. Nilainya menjadi 20%. |
| Memutar video | Unmute my speakers. | Suara aktif kembali. Putar cuplikan audio di laptop jika ingin memperdengarkan hasilnya. |
| Mengganti tampilan | Switch to dark mode. | Lihat perubahan pada aplikasi yang mengikuti tema desktop, misalnya Settings GNOME. |
| Menemukan bahan presentasi | What's on my meeting agenda? | EmberOS membaca agenda dari dokumen contoh. |

Kalimat latihan berbahasa Inggris ini diproses oleh aturan demo. Kontrol *mute* berlaku untuk keluaran speaker. Di Linux, kontrol suara memakai PipeWire bila tersedia. Kontrol cahaya mengutamakan GNOME dan dapat memakai adapter layar X11. Tema mengikuti preferensi desktop.

Untuk memperlihatkan pemulihan, ketik `What's my brightness?`, pilih persentase yang berbeda, lalu ketik `Undo that.` EmberOS membaca kembali kecerahan setelah mengembalikannya. Satu undo berlaku untuk permintaan pengaturan terakhir dalam sesi tersebut, termasuk jika permintaan itu mengubah kecerahan dan membisukan speaker sekaligus. Kamu boleh memeriksa nilainya di antara perubahan dan undo. Riwayat undo dimulai kembali saat server dijalankan ulang.

## Mengulang latihan dengan pengaturan simulasi

Untuk berlatih tanpa mengubah pengaturan laptop, jalankan perintah berikut. Urutan percakapan di atas juga bisa digunakan di mode ini.

```bash
.venv/bin/python web_ember.py --mentor-demo --port 18081
```

Buka folder yang tercetak setelah **Rehearsal Desktop** di file manager. Letakkan di samping GUI sebelum mulai merekam. Empat dokumen contoh sama-sama berekstensi `.txt`. Isi dokumen menentukan apakah berkas akan masuk ke Expenses, Meetings, atau Travel. GUI menandai tab browser sebagai simulasi. Mode latihan memakai aturan lokal dan data contoh. Pembacaan RAM berasal dari laptop yang menjalankan server.

| Adegan | Ketik di GUI | Yang bisa diperlihatkan |
|---|---|---|
| Sebelum | What's open across my browsers? | Enam tab contoh tersebar di Chrome, Firefox, dan Edge. Research notebook sudah lama dibuka dan disematkan. |
| Permintaan mentor | Fix my computer. | EmberOS mengusulkan penutupan tiga tab dan penataan empat dokumen. Empat dokumen masih terlihat di folder awal. |
| Pelaksanaan | Go ahead. | Perhatikan file manager saat dokumen berpindah. Buka Expenses untuk memperlihatkan dua berkas. |
| Sesudah | Which tabs are still open? | Tiga tab tersisa, termasuk Research notebook yang disematkan. |
| Pemeriksaan hasil | What changed? | GUI menampilkan perpindahan dokumen dan judul tab yang ditutup. |

**Cerita alternatif.** Untuk persiapan rapat, tanyakan “What's on my meeting agenda?”. Untuk laporan pengeluaran, tanyakan “Find my receipts for the expense report.” Di kedua adegan pengguna dapat menemukan isi dokumen tanpa mengetik nama berkas atau alamat folder. Buka salah satu dokumen untuk mencocokkan hasilnya. Pertanyaan ini bisa dijalankan sebelum maupun sesudah penataan.

Untuk mengulang rekaman dari awal, hentikan server dengan Ctrl+C dan jalankan kembali perintah yang sama. Setiap peluncuran membuat folder sementara baru. Clear Chat hanya membersihkan tampilan.
