# V-SREA Output Template

Fill every section. Replace the examples. Keep the tags `[Inferensi]` /
`[Asumsi Rekomendasi]` where they apply.

---

# Style Report: <judul/sumber video>

**Sumber:** <file/URL> · **Durasi:** <s> · **Format:** <WxH, rasio, fps> · **Audio:** ada/tidak
**Metrik kunci:** <N> shot · ASL <x.xx> s · <n> cut/menit · <n> cut di hook 0-3 s · <BPM> BPM · cut on beat <a/b>

## 1. Ringkasan Gaya (Style DNA)

- **Vibe/Estetika:** <contoh: Fast-paced Edu-tainment / Minimalist Cinematic / Documentary>
- **Target Software Paling Efisien:** <software + alasan singkat, misal CapCut untuk auto-caption + preset teks>
- **Pola Utama (3 aturan emas):**
  1. <aturan terukur, misal "Punch-in 100% → 112% di setiap kalimat baru, hard cut">
  2. <...>
  3. <...>

## 2. Master Style Guide (Spesifikasi Aset)

### Tipografi
| Elemen | Font (padanan gratis) | Ukuran (% tinggi frame) | Warna utama | Warna aksen | Efek | Posisi | Animasi in/out |
|---|---|---|---|---|---|---|---|
| Caption utama | ... | ... | #FFFFFF | #FFE600 (kata kunci) | Stroke 8 px #000 / shadow ... | tengah, 62% dari atas | Scale 80→100%, 4 f, Ease-Out / cut |
| Judul/hook | ... | ... | ... | ... | ... | ... | ... |

Aturan caption: <kata per baris, kapital/tidak, logika highlight kata>

### Color & Texture
| Parameter | Nilai terukur | Setting replikasi (Premiere Lumetri / CapCut Adjust / Resolve) |
|---|---|---|
| Suhu/Tint | warmth R-B <x>, tint <y> | Temp +<n>, Tint <n> |
| Kontras | luma std <x>, p5 <a>, p95 <b> | Contrast +<n>, Shadows <n>, Highlights <n> |
| Saturasi | <x> | Saturation <n>, Vibrance <n> |
| Palet dominan | <hex list> | — |
| Overlay | <grain/vignette/light leak> | Blend mode <Screen/Overlay/Multiply>, opacity <n>% |

### Audio Palette
- **Musik:** <genre/mood, BPM, struktur: intro → drop di <t>>
- **Loudness:** <LUFS>, target ekspor <-14 LUFS>
- **Daftar Wajib SFX:** <whoosh (transisi), pop (teks/stiker), riser (sebelum drop), hit/boom (reveal), click/typing ...> + kapan dipakai

## 3. Timestamped Breakdown (Bedah Detik-per-Detik)

| Timestamp | Layer Visual (A-Roll / B-Roll) | Teks & Motion Graphics | Transisi & Efek | Audio & SFX |
| :--- | :--- | :--- | :--- | :--- |
| 00:00.00 - 00:01.20 | A-roll, medium close-up, punch-in 110% | "TEKS HOOK" kuning, pop-in 3 f | Hard cut | VO mulai 0.1 s; hit SFX di 0.0 [Inferensi] |
| ... | ... | ... | ... | ... |

## 4. Blueprint Eksekusi (Langkah Replikasi)

**Setup proyek:** <resolusi, fps, sequence settings>

**Struktur track (atas → bawah):**
- V5 Adjustment/overlay (grain, vignette)
- V4 Caption
- V3 Grafis/stiker
- V2 B-roll
- V1 A-roll
- A1 VO · A2 Musik (ducking -<n> dB saat VO) · A3 SFX

**Langkah:**
1. <cut A-roll: hapus jeda > <n> ms, jump cut>
2. <punch-in: keyframe Scale ... setiap ...>
3. <caption: preset, animasi, keyframe + easing>
4. <B-roll: aturan kapan masuk, durasi, transisi>
5. <color: nilai per software>
6. <audio: musik, beat sync, SFX map, loudness>
7. <ekspor: codec, bitrate, LUFS>

**Preset yang bisa disimpan:** <daftar preset/template yang perlu dibuat sekali lalu dipakai ulang>

## 5. (Opsional) JSON untuk otomasi

Sertakan hanya jika diminta (n8n / Python / FFmpeg pipeline):

```json
{
  "format": {"w": 1080, "h": 1920, "fps": 30},
  "pacing": {"asl_s": 1.4, "punch_in": {"from": 1.0, "to": 1.12, "trigger": "sentence"}},
  "caption": {"font": "Montserrat ExtraBold", "size_pct_h": 4.5, "color": "#FFFFFF",
              "highlight": "#FFE600", "stroke": {"px": 8, "color": "#000000"},
              "words_per_line": 3, "anim_in": {"type": "scale", "from": 0.8, "frames": 4, "ease": "easeOut"}},
  "color": {"temp": 8, "tint": 0, "contrast": 15, "saturation": 10},
  "audio": {"bpm": 120, "cut_on_beat": true, "sfx": [{"event": "transition", "type": "whoosh"}]},
  "edl": [{"start": 0.0, "end": 1.2, "layer": "A", "text": "...", "transition_out": "cut", "sfx": ["hit"]}]
}
```
