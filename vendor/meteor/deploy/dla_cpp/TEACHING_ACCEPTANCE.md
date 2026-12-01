# Native teaching acceptance record

This record covers trusted course execution on the Orin. HTTP authorization,
student model isolation and browser integration have separate platform records.
Native testing does not grant permission to bypass the sandbox for imports.

## Frozen runtime

The installed executable is
`/home/jetson/teaching-platform/var/meteor/bin/meteor_teaching`.
Its SHA256 is
`4990a27b731c1b371656e763f90df0153a9946c24729bbdc317d8e9686aaad92`.
The fixed lift and normalization library hashes are listed in
`TEACHING_PROVENANCE.md`. Native test orchestration checks the executable hash
before every run and uses the existing shared hardware lock. Each run starts a
new process and therefore has an independent renderer history.

## Completed inference and temporal-render checks

On this exact executable, the complete 147-frame baseline produced all nineteen
output tensors on every frame. All 2,793 tensor comparisons were byte-for-byte
equal to the unchanged original capture, including FP16/UINT8 data, shapes and
types. Evidence is in
`var/meteor/tests/acceptance-frozen/group-01/baseline/native_result.json`.

A separate test binary linked copied, unchanged original `render.cpp`, `viz.cpp`
and `decode.cpp`. It replayed all 147 raw frames in order, with the same poses and
fixed default controls. All 2,058 comparisons passed:

- Six camera overlay JPEG files per frame were encoded-byte identical.
- Six native depth PNG files per frame were encoded-byte identical.
- The teaching BEV composite, resized with the original display rule, was pixel
  identical to the original BEV canvas region.
- The OCC preview PNG was encoded-byte identical.

This checks sequence-dependent yaw smoothing, mode hysteresis, ribbon smoothing
and BEV fusion in addition to raw inference equality. The report is
`var/meteor/tests/acceptance-frozen/group-01/render_parity.json`.

The default baseline took 107.869 seconds end to end, including startup, JPEG
decoding, raw storage and asset publication. Its accumulated preparation,
normalization, dual-DLA, GPU-tail and all19 D2H time was 15.403 seconds: 9.544 FPS
for that inference scope. End-to-end throughput was approximately 1.363 FPS.
These sequential teaching measurements are not the original batch pipeline
benchmark.

The baseline retained 216 half-second resource samples. Observed maximum host
RSS was 0.631 GiB, minimum system available memory was 24.266 GiB, maximum sensor
temperature was 51.312 °C and minimum free disk was 129.403 GiB. Host RSS excludes
some accelerator allocations. CPU counters, all thermal sensors, system memory,
disk read/write counters and network byte counters are stored in
`group-01/baseline.resources.json`. System counters can include other host work;
they are not attributed exclusively to the native process.

## Cached comparison, real occlusion and lifecycle

The native decoder threshold-recovery test passed locally without CUDA and on
the Orin. It checks a lower threshold recovers a raw 2D/3D candidate without
changing retained geometry or the generic traffic-light box class.

On the frozen executable, the complete 147-frame threshold replay inferred zero
frames and reused all 147, taking 75.935 seconds end to end. Real occlusion
inferred all 147 frames, taking 90.284 seconds. Each frame's packed RGB hashes
proved that only CAM_FRONT_LEFT changed to black before normalization. Frame
zero changed 18 of 19 raw outputs; the ego traffic-light head was unchanged for
that side-camera mask, consistent with its front-wide/front-narrow inputs.

The expanded artifact test passed all three complete sequences. It also read
raw NPZ depth_mean, ego, trajectory and stationary tensors independently and
verified exported depth binaries, all trajectory candidates, selected mode and
stationary state for every baseline and occlusion frame. Baseline and threshold
ego state and traffic-state values matched over all 147 frames, demonstrating
independent state replay in the same frame order. Evidence and assets are in
`var/meteor/tests/acceptance-frozen/group-01/{baseline,threshold,occlusion}`.

After the repeat series, the bounded cancellation test on the exact frozen
executable returned exit 130, terminal `cancelled`, two complete published frames
out of 147 and a 0.814633478-second cancellation-to-exit time. The final report is
`var/meteor/tests/final-frozen-cancellation/cancellation_acceptance.json`.
A package with the first two camera names swapped failed before inference in
0.104140256 seconds, with exit 1, zero completed frames and
`Model camera order mismatch`. No model inspection or frame directory was
created. Its report is
`var/meteor/tests/final-frozen-invalid-camera/rejection_acceptance.json`.
Neither check changed the installed binary, libraries or course assets.

## Repeat acceptance

At least ten consecutive complete baseline/occlusion pairs are required on the frozen runtime,
with one full cached threshold replay in the first group. Every baseline also
compares its 2,793 tensors against the original reference. The first group keeps
its full raw and visual assets. Subsequent groups preserve terminal results,
input pixel proofs, per-frame JSON digests, raw manifests/digests, timing/resource
samples and logs before removing only their own generated frame/raw directories.

`tests/run_trusted_acceptance.py` performs these runs;
`tests/verify_teaching_run.py` checks assets and structured values against raw
heads; `tests/summarize_acceptance.py` requires the configured total pair count,
ten consecutive pairs in one boot, one frozen executable, complete proofs and
the original render-parity report before writing
`var/meteor/tests/acceptance-frozen/acceptance_report.json`.

Four pairs and the first threshold replay completed before an unexpected host
restart on 2026-11-23 at approximately 11:05 UTC. Every completed baseline passed
all 2,793 original-reference comparisons. The interrupted fifth baseline has no
terminal result and is excluded from acceptance. Its old `live.json` reports 88
published frames, but after reboot only 57 frame JSON files parse; another 31 are
empty. The old log also contains NUL bytes. This is evidence of incomplete
persistence at the reboot boundary, not a successful cancellation or a completed
native run. The cause of the reboot has not been established.

The interrupted directory is preserved under
`acceptance-frozen/interruptions/group-05-boot-13c2c061`. Complete compact evidence was also
copied off the Orin. The resumed test harness requires an explicit start group,
checks the frozen executable hash, refuses existing output directories and
periodically flushes resource checkpoints. Native atomic rename protects readers
during normal execution; it does not promise power-loss durability for every
generated asset. Recovery must verify terminal state and content hashes.

After the host recovered, the series resumed explicitly at group 05 and
completed through group 14 without another restart. The strict summarizer was
run with `--expected-pairs 14 --expected-continuous-pairs 10` and passed. Its
`continuous_segment` is groups 05–14, ten consecutive complete pairs in boot
`4f71c36f-df4d-4099-a81e-34fb2268ce8b`, on the frozen executable above.
The resumed series started at 11:12:13.669817 UTC; the last native process
completed at 12:12:42.244704 UTC and its artifact verifier passed at
12:12:57.813465 UTC. These are recorded run and verifier times, not a claim that
the GPU was continuously busy for the whole interval.

The final machine-readable report is
`var/meteor/tests/acceptance-frozen/acceptance_report.json`. It records:

- Fourteen complete baseline runs and fourteen complete real-occlusion runs,
  plus one complete threshold replay: 29 runs and 4,263 completed frames.
- All 39,102 baseline/reference tensor comparisons passed byte-for-byte.
- All 2,058 original temporal-render comparisons passed on the retained first
  sequence under fixed default controls.
- Every baseline and occlusion inferred all 147 frames. Threshold replay reused
  all 147 raw frames and inferred none.
- Every occlusion proof changes only the front-left packed RGB input. Its
  resulting digest equals the independently computed SHA256 of 995,328 zero
  bytes; every complete occluded raw-frame archive differs from its baseline.
- `completion_validated: true`, `trusted_course_only: true`, and
  `isolation_validated: false`. The whole history retains `uninterrupted: false`
  and `stability_result: host_restart_interrupted_series`; the successful later
  ten-pair continuous segment does not erase the earlier interruption.

Oracle evidence for groups 02–08 was reconstructed after successful cleanup.
The supervising agent had observed the actual verifier PASS, and the harness
removed those groups' generated raw/frame directories only after the verifier
returned success. Their `verification.json` files explicitly identify that
historical source, bind the surviving native results, raw manifests and frame
proofs by SHA256, and state that they were not generated at the original check.
Those already-removed assets cannot be independently replayed from the compact
records. Group 02 preceded the extra full-OCC first/last-frame raw oracle; all
groups in the continuous 05–14 segment included that oracle. Group 01 was
revalidated using its retained complete data. Groups 09–14 have direct verifier
records written only after all assertions passed. The aggregate report lists
all seven historical attestations and their limitations.

The summarizer requires successful hash-bound oracle records, exact agreement
between durable summary rows and verified runs, and consecutive group numbers
in one known boot. Read-only JSON regression tests independently confirmed that
missing verification, added summary-only pairs and modified evidence are
rejected, and that multiple boot IDs cannot be reported as uninterrupted.

## Observed timing and resource range

Across the fourteen baselines, native total elapsed time was 107.869–183.020
seconds per 147 frames (0.803–1.363 FPS), while the narrower inference metric was
9.457–10.636 FPS. Occlusion elapsed time was 90.284–204.079 seconds
(0.720–1.628 FPS), with inference at 10.065–12.070 FPS. The one threshold replay
took 75.935 seconds (1.936 FPS) with zero inference. These totals include startup,
JPEG decode, render/export and disk writes, but do not measure authenticated
HTTP transfer or browser display. The wrapper's wall time is recorded separately.

The 29 complete runs retained 6,515 resource observations. Observed maximum
native host RSS was 0.713 GiB, minimum system available memory 23.252 GiB,
minimum free disk 112.616 GiB and maximum thermal-sensor reading 52.5 °C.
Per-run system CPU busy averages ranged from 3.743% to 11.257%. Host RSS does
not include every accelerator allocation, and these extrema are sampled values,
not guaranteed absolute peaks. The median sampling interval per run was about
0.503–0.504 seconds, but blocking disk activity caused a maximum interval of
57.578 seconds. The record therefore does not establish continuous half-second
telemetry. Per-device network/disk byte deltas and individual sensor maxima are
preserved in the aggregate report; they include other host activity.

Concurrent platform asset publication copied and hash-verified roughly 1.3 GiB
without executing engines. Its three measured mode durations total
183.15027479 seconds. Exact wall start/end were not captured: a notice was
retained around 11:16:32 UTC and the work was complete by 11:22 UTC. These are
approximate bounds, not precise overlap measurements. This additional disk
traffic can affect native end-to-end timing and is recorded in
`workload-host-publication.json`.

The final original-source verification again checked all 1,486 inventoried
files and reported `unchanged: true` with no changed or missing files. Its
deployment report is `var/deployment/meteor/original-source-after.json`.
Compact final evidence, including the aggregate, per-run proofs/resources,
oracle provenance, interruption, lifecycle checks and source verification, was
also copied off the Orin to the workspace at
`var/acceptance/native-20261123`. Only the first repeat group retains full raw
and visual assets on the Orin; later groups retain compact evidence as planned.
