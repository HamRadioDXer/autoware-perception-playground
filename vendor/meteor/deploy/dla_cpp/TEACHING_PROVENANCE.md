# Teaching adapter provenance

The original deployment is `/home/jetson/meteor`. Teaching sources, builds,
libraries, model copies, datasets and acceptance artifacts live separately under
`/home/jetson/teaching-platform`. The original release was only read. The platform
source-verification utility reported all 1,486 original inventoried files
unchanged during integration and again after the final frozen-runtime tests on
2026-11-23. The final report is
`var/deployment/meteor/original-source-after.json`, with an off-host copy at
`var/acceptance/native-20261123/original-source-after.json`. Re-run
`scripts/verify_meteor_source.py` to verify that external source inventory after
future deployment work.

## Modification inventory

- `deploy/dla_cpp/teaching_main.cpp` is a new bounded per-frame executable. It
  calls the existing `md::Hybrid` normalization, DLA0/DLA1 backbone and GPU-tail
  stages, retaining all nineteen raw tensors. New work consists of contract and
  digest validation, raw-cache persistence, threshold arguments, input masking,
  structured result export, asset publication and cancellation handling.
- `deploy/dla_cpp/CMakeLists.txt` adds `meteor_teaching`, a pure decoder test and
  an optional original-renderer parity test. The original batch target remains.
- `deploy/cpp/render.hpp` and `render.cpp` add an optional observation object
  exposing already-computed detections, mode state, stationary-head health,
  semantic layers, risk layer and BEV composite. Vehicle and VRU thresholds are
  explicit runtime settings with the original 0.35 and 0.15 defaults. Capturing
  results does not perform another decode or temporal-state update.
- `deploy/cpp/viz.hpp` and `viz.cpp` optionally expose a transparent path-ribbon
  layer from the original projected polygon and line coordinates. The existing
  ribbon update and original drawing path remain in use.
- `scripts/build_meteor_native.sh` builds the separate executable and the
  existing lift/normalization plugin sources. Candidate libraries are kept
  separate until numerical compatibility succeeds; application libraries are
  pinned by SHA256.
- `deploy/dla_cpp/tests/teaching_decode_test.cpp` verifies threshold recovery and
  original decoded coordinate/class semantics on identical synthetic tensors.
- `tests/verify_teaching_run.py` checks complete assets, depth-mean values,
  trajectory candidates/stationary fallback, traffic-state probabilities, OCC
  coordinates, cache replay and actual masked-pixel/output changes.
- `tests/cancel_teaching_run.py` verifies cooperative cancellation and complete
  partial-frame publication on the shared hardware lock.
- `tests/render_parity_main.cpp` links a separately copied original renderer.
  It compares the entire sequence's six camera overlays, six depth tiles, BEV
  rendering and OCC preview with teaching artifacts.
- `tests/run_trusted_acceptance.py` runs administrator-selected trusted course
  inputs under the shared hardware lock, samples system/process resources, and
  preserves compact evidence before deleting its own optional repeat artifacts.
- `tests/summarize_acceptance.py` checks the completed pair count, frozen binary,
  per-frame proofs, hash-bound oracle verification, exact summary membership,
  consecutive groups in one boot and reference/render results before aggregating
  resources and timings into a machine-readable native acceptance record. It
  retains historical verification limitations and interruption evidence.
- `TEACHING.md`, this file and `TEACHING_ACCEPTANCE.md` document the contract,
  source provenance and observed validation separately.

The backbone, tail, TensorRT engine wrapper, CUDA normalization, lift plugin,
dataset loader, raw NPZ implementation, decoder, training/model architecture,
original batch runner and reference dataset algorithms were not rewritten.
New visualization exports derive from original outputs and do not substitute
models or infer a per-box traffic-light color association.

## Fixed reference inputs

The unchanged original reference capture is
`/home/jetson/meteor/out/dla_pipeline_release_validation/capture`.
The course has 147 frames, eight model inputs and nineteen output tensors per
frame. Camera geometry is baked into the GPU tail; compatible imports must
match the same geometry and explicit IO contract.

SHA256 of the fixed course components used by native regression:

```text
backbone_b4_dla_int8.engine
ca78f1d539ffda0735bd051cdc8b098aefe8e9fa2e71fdd02ecdc0db00fe113f
gpu_tail_int8.engine
4bc95692143303ad17f29d46a9e74060236f8a5d471605f21ad8cc5c381b02c4
calibration.json
759bd3403046cc3e681c20d9233331967d719bf63de471dbab2f30224e22a990
libmeteor_lift.so (rebuilt, numerically validated)
cba0ef5476aa77017e84932570c416e0ad1866d82d0fb3b6bdda783a4ca19310
libdla_normalize.so (rebuilt, numerically validated)
792d54db0a6172e66eaa44cff9eddb12fd640939270847f067180f357e3e8252
```

For temporal render parity, unchanged original `deploy/cpp` files were copied
to `var/meteor/render-reference-src` in the teaching deployment. Their hashes:

```text
render.cpp  1b5f3a1e1e6ed2666394b16a98ea28e7e8d7a55b2b2934a59745d281d45fd40d
viz.cpp     1fea72bc6b195c4e43ac3e0f25378ebbc17dcc31cb61354bf6fb4a036147936f
decode.cpp  1a7968eae244bc4ad989f20b853c27de36ced8ec93c03f87de76d00cddeff8fc
```

This snapshot is built only into `meteor_render_parity`. Production
`meteor_teaching` never links both renderer implementations, and each process
owns its own original temporal state.

## Evidence boundaries

All19 raw tensor equality demonstrates inference compatibility. Original-source
render parity demonstrates the sequence-dependent decoding and rendering path
under fixed default controls. Schema/asset checks demonstrate that the web
consumer receives complete data. None of these tests alone proves HTTP
authorization, job scheduling, upload isolation, UI behavior or teaching-score
persistence; those have separate platform acceptance tests.

The native acceptance utility is explicitly for the trusted installed course.
It does not authorize running student engines outside the platform sandbox and
does not claim that native-only tests validate namespace isolation.
