# Scale check: is CMDJ2's variant count really orders of magnitude above SWORD?

Script: `work/lazy_router/check_variant_scale.py` → `scale_check.json`.

## The comparison was not like-for-like

`work/rustdos_vram_stream/sword/memory_assets/variants.jsonl` has **79
variants** — but they are whole blocks: 43 `rect`, 24 `write8`, 12 `linear`.
The 43 rect blocks alone have a summed area of **601,794 px** (mean 13,995 px,
e.g. 176×144 = 396 8×8 tiles).  CMDJ2's **11,386** entries are **8×8 index
tiles** (64 px each; summed area 728,704 px).  The raw 144× quotient is just
block-vs-tile unit mismatch.

## Same-unit check (unique index tiles from the real frames)

| | SWORD | CMDJ2 |
|---|---:|---:|
| window | 6,010–13,500 ms | 160–57,900 ms |
| duration | 7,490 ms | 57,740 ms |
| frames/states | 349 | 308 |
| unique 8×8 tiles | **1,645** | **11,386** |
| unique 16×16 tiles | 659 | 4,681 |
| unique 8×8 per emulated second | 219.6 | 197.2 |
| unique 16×16 per emulated second | 88.0 | 81.1 |
| first 7.5 s unique 8×8 (same duration) | 1,645 | 2,827 (1.72×) |

- Raw same-unit ratio is 6.92× for 8×8 (7.10× for 16×16), while the CMDJ2
  capture is **7.71× longer**.  Per second the CMDJ2 tile rate is *slightly
  lower* than SWORD's (197 vs 220 for 8×8).  It is not an order of magnitude.
- SWORD's 43 rect block variants cover 601,794 px vs CMDJ2 11,386×64 =
  728,704 px (1.21×) — same order of magnitude by unique tile area.
- First 7.5 s of CMDJ2 has 2,827 unique 8×8 tiles; it includes boot/menu,
  palace, heavy dialogue typewriter frames; SWORD's 7.5 s is town gameplay.

Conclusion: **the 11,386 count itself is not a bug or an outlier.**  It is
what a 57.7 s capture of a dialogue/typewriter-heavy game yields at 8×8
granularity.  Comparing it against SWORD's 79 whole-block variants was a bad
presentation on my part.

## But the concern still points at the real gap

11,386 is a **tile-pattern dictionary**, not a SWORD-like block registry:

- SWORD's variant identity comes from whole write blocks (and 3 shapes); our
  v1 identity is a fixed 8×8 grid square.  The block-level merge has not been
  done yet.
- 2,973 of 11,386 variants occur in only **one state**; `occurrence_count==1`
  for 7,434 (placed once; can persist in later states).  Heavy tail: top
  1,000 variants cover ~70% of the 180,335 variant-state visible pairs; the
  rest is a long tail of glyph/typewriter fragments, fades and one-off art.
- 20,398 `variant_id + local colour signature` entries are **HD cache keys**,
  not variant identities; colour signatures multiply a subset (2,798
  variants have >1 signature; max 9).  Putting that next to SWORD's 79/175
  is also a units mismatch.

So: the number is explained, but **to reach SWORD-like "stable block assets"
we still need block formation (merge tiles / draw-block grouping) and a reuse
filter**.  The scale check does not prove the tile model is the final model.

## After the merge (done)

`work/cmdj2/planar_block_assets/` merged changed 4-connected tile components
into blocks: **11,386 tile variants → 469 block variants** (24.28×), 533
block occurrences, 6 baseline states.  Same-unit comparison now:

| | SWORD | CMDJ2 merged blocks |
|---|---:|---:|
| window | 7.49 s | 57.74 s |
| variants | 79 | 469 |
| variants / emulated second | 10.5 | 8.1 |
| gameplay-only (≥42.61 s) | — | 73 unique blocks / 77 occurrences |
| median rect area | 14,080 px | 1,344 px |

After the merge the counts are same-order per time (8.1 vs 10.5 blocks/s) but
the CMDJ2 blocks are still smaller (median 1,344 px vs 14,080 px), and 432 of
469 blocks appear only once (heavy dialogue/typewriter tail).  See
`work/cmdj2/planar_block_assets/README.md`.
