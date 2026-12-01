# Native EXP10 adapter

`meteor_teaching` is a separate executable. It reuses the validated `md::Hybrid`
dual-DLA backbone and GPU tail, all 19 outputs, decoder, and rendering math. The
existing `meteor_dla` batch executable remains available. No Python model, model
conversion, training, or mocked inference is used.

Build on the supported Orin with `scripts/build_meteor_native.sh`. Its default
installation is `var/meteor/bin/meteor_teaching` under the teaching platform.
Newly built plugin libraries go to `var/meteor/lib-candidate`; they must pass
engine compatibility and raw numerical regression before replacing an installed,
validated library. The application pins the installed plugin hashes. Do not
install into or change the original `/home/jetson/meteor` deployment.

## Invocation and lifecycle

```sh
meteor_teaching --assets /assets --scene /scene --output /output \
  --raw-cache /cache --mode baseline --th2d .30 --th-vehicle .35 --th-vru .15
meteor_teaching --assets /assets --scene /scene --output /output \
  --raw-cache /cache --mode threshold --th2d .15 --th-vehicle .20 --th-vru .10
meteor_teaching --assets /assets --scene /scene --output /output \
  --raw-cache /cache --mode occlusion --mask-camera CAM_FRONT_LEFT
```

Paths are supplied only by the backend sandbox adapter. The backend owns the
global hardware job lock; it must serialize native runs and import smoke tests.
`--frames N` limits the scene prefix. `--check` validates assets, course geometry,
and actual TensorRT IO without inference. `--check --frames 1` also executes a
one-frame smoke test; without `--raw-cache`, that smoke cache is inside output.
`--reference DIR` compares every produced tensor byte-for-byte against
`DIR/predictions/0000.npz`, failing with `regression_failure.json` on a mismatch.

SIGINT/SIGTERM stop admission between frames. In-flight inference, raw storage,
and a frame publication finish before a `cancelled` terminal result. Exit status
is 0 for completed, 130 for cancelled, and 1 for failure. Completed frame assets
remain readable on cancellation. The process retains at most one input/output
frame plus bounded engine/render buffers; the scene retains metadata only.

Each invocation owns its temporal renderer state. Threshold views replay frames
from the beginning using the same cached tensors, so yaw smoothing, BEV fusion,
mode hysteresis, and ribbon smoothing cannot leak across comparisons. Seeking
on the web uses completed frame artifacts. It does not rerun a renderer in an
arbitrary order.

## Model and input contract

Only prepared dual-DLA packages are supported. The native runtime's
`assets.json` must list exactly these files with SHA256 values:
`backbone_b4_dla_int8.engine`,
`gpu_tail_int8.engine`, `libmeteor_lift.so`, `libdla_normalize.so`, and
`calibration.json`. It must declare `calibration_domain: dataset_replay` and the
eight camera names in the model order below. Student uploads cannot select
arbitrary executable scripts or replace the application's trusted libraries.
This executable validates layout and digests; process isolation and upload
authorization are the backend's responsibility. This internal runtime manifest
is assembled by the backend. A student upload instead contains the two engines,
`calibration.json` and `model_manifest.json`; its declared runtime/plugin hashes
must match the installed platform. It does not supply executable plugin files.

Model order is `CAM_FRONT_WIDE`, `CAM_FRONT_LEFT`, `CAM_FRONT_RIGHT`,
`CAM_BACK_WIDE`, `CAM_BACK_LEFT`, `CAM_BACK_RIGHT`, `CAM_FRONT_NARROW`,
`CAM_BACK_NARROW`. All eight 768×432 RGB CHW inputs remain present. The six web
panels use FL/FW/FR above BL/BW/BR. A hidden narrow camera is still a model input.
Occlusion replaces one selected displayed camera's image with black pixels
before the original CUDA normalization (`uint8 / 255 → FP16`) and inference.

`manifest.json` provides `cams` and per-frame `imgs`. `ego_motion.npz` supplies
`v0` and `pose` by source frame ID. Geometry must exactly match the calibration
baked into the GPU engine. Imported packages must support the same fixed
backbone/GPU feature boundary, scalar float32 `v0`, static linear IO and complete
19-output contract. Dynamic shapes, extra inputs, monolithic GPU engines, ONNX
auto-building and arbitrary checkpoints are unsupported. `model_inspection.json`
and `native_result.json.tensor_contract` record actual IO shapes, types, roles,
and byte sizes.

## Files and wire format

`live.json` is atomically replaced after each completed frame. It provides
`status`, `completed_frames`, `total_frames`, `latest_frame`, `frame_json`, and
`elapsed_s`. Each `frames/0000/frame.json` is published after its assets exist.
`native_result.json` is the terminal result, including frame references, actual
tensor contract, inference/reuse counts, timings, and numerical comparison
evidence. Filenames use ordinal frame position; `frame_id` is the source manifest
frame ID as a string. `index` and `frame_index` are ordinal integers.

All `frame.assets` leaves are paths relative to output. The backend converts
these to authenticated URLs. Camera asset keys are `rgb`, `overlay`, `depth`,
`segmentation`, `overlay_2d`, `overlay_3d`, `overlay_path`. The last three are
transparent PNG layers at 768×432; raw RGB uses that same size. The original
native composite and depth tile are 375×210; semantic class color tiles are
192×108 with the original 21-class taxonomy colors. `cameras[CAM].boxes2d` uses
original 768×432 coordinates and includes class, score, center, width, height and
`default_visible` (painted road class 7 is hidden by the established default).
`depth_mean_binary` is the independent continuous expected depth head, converted
to little-endian float32 metres at its native 96×54 resolution. The matching
`cameras[CAM].depth_mean` metadata gives dimensions, format, units and statistics.
The 64-bin depth image remains a separate visualization.

BEV assets are `bev` (original native composite), `bev_semantic` (semantic crop
plus grid), `bev_full_semantic` (full semantic raster), and `bev_risk`
(transparent cropped risk layer). Their coordinate ranges and pixel sizes are
in `frame.bev`. Objects are the renderer's thresholded, NMS-filtered and yaw-
smoothed objects. Every object's `future_paths`, `selected_mode` and
`probabilities` retain all three agent forecasts; `future_xy` is the selected
forecast. Its stationary state follows the original health check and trajectory
distance fallback, with `stationary_source` identifying the branch. Ego paths
contain all three model candidates; selected mode
and probabilities match the renderer's mode hysteresis. `future_xy` is in ego
metres, with x forward and y left, at 0.5-second intervals.

`traffic_light` holds one ego-relevant frame classification with probabilities
ordered `none`, `green`, `yellow`, `red`. It is independent of generic per-camera
2D light boxes and must not color individual light boxes as if associated.

`occupancy_binary` is a headerless array of four uint8 values per occupied voxel:
`[row, column, z_index, class]`. Metadata says `row_col_z_class_u8`, grid
`[200,200,16]`, resolution 0.4 m, origin `[40,40,-1]`, axis signs `[-1,-1,1]`.
Cell centers are `x=40-(row+.5)*.4`, `y=40-(column+.5)*.4`,
`z=-1+(z_index+.5)*.4`. It retains every nonzero argmax class. Classes are free,
obstacle, vehicle, two-wheel, pedestrian, road, sidewalk, vegetation, building,
pole/sign. The preview reuses the original ±24 m lower-ten-level rendering with
building hidden; the binary supports full-range and class controls.

Raw NPZ files retain original FP16/UINT8 bytes. `raw_manifest.json` binds the
assets, scene manifest, ego motion, occlusion variant, tensor contract, image
digests and output-file digests. Threshold replay validates these before reuse.
Lower thresholds can therefore recover candidates absent in the initial view.
Baseline and occlusion modes always infer. Each variant needs a distinct cache.

## Validation

`teaching_decode_test` checks 2D/3D threshold recovery from identical raw tensors
and the coordinate/class contract. It can also be built without CUDA:

```sh
g++ -std=c++17 -I ../cpp tests/teaching_decode_test.cpp ../cpp/decode.cpp -o /tmp/teaching_decode_test
/tmp/teaching_decode_test
```

Native acceptance additionally requires baseline raw equality against the
validated deployment, complete per-frame assets, threshold replay with zero new
inferences, actual occlusion changing model outputs, a cancellation run, and a
negative model-contract check. Inference timings include preparation, dual DLA,
GPU tail and all19 D2H. Startup, JPEG decoding, file saving and visualization are
excluded from that metric and included in total elapsed time. Sequential teaching
throughput must not be reported as the original pipelined benchmark FPS.
