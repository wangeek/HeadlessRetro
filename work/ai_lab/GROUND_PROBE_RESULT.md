# Ground probe — first round result

## What was run

All jobs: SDXL base 1.0 + SDXL Tile ControlNet, 512×312, 24 steps,
dpmpp_2m/karras, seed 12345. No LoRA. Prompt/negative saved in the JSON results.

| batch | input | denoise | CN | cfg | result |
|---|---|---:|---:|---:|---|
| A/B | raw NN ×8 | .35 | .8 | 6 | still blocky/pixelated; mean abs diff 9.63 |
| A/B | ScaleFX | .35 | .8 | 6 | worm pattern retained; diff 8.47 |
| sweep2 | raw NN ×8 | .50 | .8 | 6 | still block grid |
| sweep2 | raw NN ×8 | .60 | .6 | 6 | vertical ribbon artifacts |
| sweep2 | raw NN ×8 | .70 | .4 | 6 | psychedelic/over-detailed |
| sweep2 | ScaleFX | .60 | .4 | 6 | thick lava/worm ribbons get worse |
| sweep3 | raw NN ×8 | .45 | .6 | 8.5 | grid remains |
| sweep3 | **raw bilinear** | **.50** | **.5** | **8.5** | **small pebble/grain texture, no thick worms** |
| sweep3 | **raw bilinear** | **.45** | **.7** | **7.5** | **soft speckled dirt, no thick worms** |

Contact sheet: `results/ground_probe/ground_probe_contact.png`.
Metrics: `results/ground_probe/ground_probe_metrics.json`.
Job details/params: `ground_probe_result.json`, `ground_sweep2_result.json`,
`ground_sweep3_result.json` in the same directory.
Outputs (512×312) are there too.

## Reading

- At denoise .35 the image barely changes: `raw NN` keeps the 8× block grid and
  `ScaleFX` keeps the worm pattern.
- Raising denoise while keeping the original pixel/stroke pattern does not turn
  it into dirt: SDXL amplifies the orange pattern into ribbons/psychedelic
  textures. The ScaleFX-worm input is especially bad, supporting the hypothesis
  that ScaleFX ground should not be fed to the AI.
- The first usable direction is **do not give AI nearest-neighbor block grid or
  ScaleFX worms**. Smooth the raw 64×39 ground to 512×312 with bilinear, raise
  CFG to ~7.5–8.5 and use the stronger dry-soil prompt: denoise .45–.50,
  CN .5–.7 produced small pebble/grain texture without thick worms.
- It is **not final quality yet**: the bilinear candidates still show a somewhat
  repeated pebble/bubble motif and are smoother than hand-painted dirt. Next
  sweep should vary a light pre-blur / prompt / CN .3–.5 around the two bilinear
  winners, and evaluate wrap seams before scaling to a full scene.

## Next candidate settings

- Input: raw 64×39 ground -> bilinear 512×312 (do not use ScaleFX for ground).
- `denoise .45–.50`, `CN .5–.7`, `cfg 7.5–8.5`, 24+ steps, seed 12345.
- Try `ImageBlur` radius 0.5–1 at 512 or a slight low-pass before VAE encode to
  kill the remaining block pattern without losing the original dirt palette.
- Keep the high-CFG prompt (`dry red-brown dirt soil...`) and negative
  `fire, flames, lava, worm, ...`; do not add style LoRA yet.

## Larger-source follow-up (same day)

The 64×39 crop is not a tile-aligned rectangle. The 176×144 SWORD town block is
exactly 11×9 cells if measured with a 16 px grid (not an asset identity claim).
The 64×39 crop spans **4 columns × 3 rows = 12 grid cells** (64 is 4 full cells,
39 = 14+16+9 px over three rows); its area is 2496 px² = **9.75 tile-equivalents**.

I also tried a larger **pure-ground** rectangle: the largest all-ground rectangle
inside the raw block is 134×39 (x=42..175, y=98..136), spanning 9×3 grid cells
and ~20.4 tile-equivalents. It was bilinearly raised to 1024×304 (real source
area ~2.1× the 64×39 patch):

- `inputs/ground_probe/ground_large_1024x304.png`
- `ground_large_large_bilin_d50_c50_cfg85_00001_.png`
- `ground_large_large_bilin_d45_c70_cfg75_00001_.png`
- prompt variant removing pebble/bubble wording:
  `ground_prompt_finegrain_00001_.png`

All three succeeded at 1024×304 (~20 s each). They kept the orange dirt and
avoided the ScaleFX worm, but ended in a **very dense repeated round-pebble /
roe-like micro-texture**. Changing the prompt to "very fine soil grain ... no
stones" did not materially escape that texture. So more source area helps
SDXL's context and does not hurt, but it is not a magic fix at this denoise:
the interpretation bias of base SDXL + Tile (orange pattern -> pebbly swirls)
is still the limiting factor. Next, rather than only enlarging the crop, use
the larger scene/mask to give the model a semantic ground region and consider
changing the base/style model or lower CN further.
