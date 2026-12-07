# Pattern: "SFX demo reel" (TikTok @1cho.mejia, "TOP 5 SOUND EFFECTS")

Analysed from two 7-8 s, 576x1024, 30 fps videos (`/video/7708574785709690133`, `/video/7702147845599579393`).
Each video = 4-5 SFX demos back to back. No music, no VO: the SFX ARE the soundtrack (-22 to -27 LUFS raw).
Measured = no tag. `[Inferensi]` = deduced.

## Layout (static, 9:16)
- Background: dark NLE/DAW timeline (#262427), faint track rows + timecode ruler (tiny grey digits,
  ~1.1% of frame height, top 5%). A 2 px playhead line (red in video 1, blue in video 2) spans full height with a
  handle at the top and sweeps left to right, wrapping back to the left edge `[Inferensi: ~1.4 s per sweep]`.
- Title "TOP 5" (white, bold grotesque, box h 5.6%, y 16-22%) + "SOUND EFFECTS" (#1871ED blue, y 22-25%).
- SFX name in quotes, y 28-31%, ~2.3% high, white (yellow #F3F669 for the highlighted one). Changes on every SFX cut.
- Waveform card: rounded dark-navy box (x 14-73% of width, y 33-40%), blue bars (#1E6EF0), white centre line = fixed
  playhead. The waveform is the real SFX waveform scrolling right to left under the centre line, so every click
  spike crosses the line exactly when it plays.
- B-roll card: rounded rectangle (r ~6%), x 6-94%, y 45-80%, one clip per SFX.
- CTA fixed at bottom: "THE COMPLETE BUNDLE / LINK IN BIO" (white, y 84-89%).

## Sync rules (frame numbers at 30 fps)
- Every SFX starts on a hard cut of the B-roll card + a new SFX name. Audio onset lands 0-2 frames AFTER the cut
  (video1: cut 1.50 -> click 1.56; cut 7.63 -> hit 7.66). Shot length = SFX length (1.3-3.0 s).
- MECHANICAL CLICKS: 7 clicks at 0.06, 0.26, 0.47, 0.67, 0.87, 1.10, 1.34 s after the cut (0.20-0.21 s apart, last gap 0.24).
  Click centroid 1.9-2.6 kHz, ~0.07 s each. The B-roll card is replaced by a flat colour card (dark red in video 1,
  navy #1E2250 in video 2) and a sentence is typed ONE WORD PER CLICK: "These"(5.42) "SFX"(5.63) "are"(5.84)
  "SO"(6.04) "GOOD"(6.25) "its"(6.47) "crazyyyy"(6.71). Text white, ~3.5% high, small, left-to-centre aligned, 1-frame pop (no easing).
- CHARGE (+ clicks / + data UI): rising build, fat waveform on the right half. During the build the next B-roll
  wipes in with a 4-strip vertical slice transition (strips slide in staggered, ~16 frames: 2.70 -> 3.30), landing on the hit.
- CAMERA FLASH: impact 0.12-0.14 s (centroid 2.5-3.5 kHz) with ~0.4 s tail. Visual = literal flash: the new clip's first
  frames are blown out (+2 EV, white/warm), decaying to normal over ~7-8 frames (3.37 -> 3.60). A 0.12 s double cut (flash frame)
  sits right before it (3.30 / 3.42).
- DATA UI: quiet ticks/chirps, centroid 3.1-4.4 kHz, 0.07 s each, shimmer tail up to 6.8 kHz (0.6 s). `[Inferensi]`
- B-roll choice is unrelated to the SFX name (street, shrine, konbini, neon): it only needs to be cinematic and
  colourful so the card reads as "a clip with this sound on it".

## Rebuild recipe (what to implement)
1. Render the timeline background + title + CTA once; keep them fixed for the whole video.
2. Per SFX: place it on the audio track at its cut frame + 1; compute its waveform (RMS per 1/60 s) and draw it
   scrolling so the sample being played sits under the centre line.
3. Swap the B-roll card and the quoted name at the cut frame. Hard cut, no crossfade.
4. For click SFX, trigger one word of text per detected onset (use onset times from the SFX itself).
5. For the flash SFX, add a 7-frame exposure decay on the first frames of the next clip; for the charge SFX, add the
   4-strip slice transition ending on the hit frame.
6. Mix: SFX only, normalise to -14 LUFS for posting (the originals are quieter).
