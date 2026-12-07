---
name: ek-audio-clean
description: Clean and normalise audio: high-pass, FFT denoise, compression, two-pass loudnorm to -14 LUFS (true peak <= -1.5), optional music bed with sidechain ducking under speech; verifies the result. Use for audio bersih, normalize volume, denoise, background music.
---

# ek-audio-clean
`python scripts/audioclean.py INPUT [--out OUT --denoise off|light|strong --target -14 --tp -1.5 --music bed.mp3 --music-gain -18 --duck 10 --no-compress]`
- Video stream is copied. Output loudness is measured with ebur128 and the exit code is 3 if outside +-1 LU / peak limit.
- With `--music`, the bed is mixed first (ducked by the voice), then loudness is normalised on the final mix.
- Tested: speech -13.9 -> -14.0 LUFS; noisy synthetic -33.3 -> -14.0; ducking measured (bed ~1.4-3 dB lower under speech with a loud synthetic voice). Tune `--duck`/`--music-gain` by ear for real music.
