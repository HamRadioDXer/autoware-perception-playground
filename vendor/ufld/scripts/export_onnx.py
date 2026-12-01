#!/usr/bin/env python3
"""Export the official UFLDv2 CULane ResNet-18 checkpoint on CPU."""

import argparse
import sys
import types
from pathlib import Path

import onnx
import torch


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--upstream",
        type=Path,
        default=Path("third_party/Ultra-Fast-Lane-Detection-v2"),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    upstream = args.upstream.resolve()
    sys.path.insert(0, str(upstream))

    # model_culane imports initialize_weights through utils.common.  That
    # training helper imports NVIDIA DALI at module load time, although DALI is
    # irrelevant for export and every parameter is replaced by the checkpoint.
    common_stub = types.ModuleType("utils.common")
    common_stub.initialize_weights = lambda *models: None
    sys.modules["utils.common"] = common_stub

    # Imported after adding the pinned upstream checkout to sys.path.
    from model.model_culane import parsingNet  # pylint: disable=import-error,import-outside-toplevel

    model = parsingNet(
        pretrained=False,
        backbone="18",
        num_grid_row=200,
        num_cls_row=72,
        num_grid_col=100,
        num_cls_col=81,
        num_lane_on_row=4,
        num_lane_on_col=4,
        use_aux=False,
        input_height=320,
        input_width=1600,
        fc_norm=True,
    )
    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    raw_state = checkpoint["model"]
    state = {
        (name[7:] if name.startswith("module.") else name): value
        for name, value in raw_state.items()
    }
    missing, unexpected = model.load_state_dict(state, strict=False)
    if missing or unexpected:
        raise RuntimeError(
            f"Checkpoint mismatch: missing={missing}, unexpected={unexpected}"
        )
    model.eval()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    sample = torch.zeros((1, 3, 320, 1600), dtype=torch.float32)
    with torch.inference_mode():
        torch.onnx.export(
            model,
            sample,
            args.output,
            input_names=["input"],
            output_names=["loc_row", "loc_col", "exist_row", "exist_col"],
            opset_version=17,
            do_constant_folding=True,
        )

    exported = onnx.load(args.output, load_external_data=True)
    onnx.checker.check_model(exported)
    print(f"Validated ONNX model: {args.output} ({args.output.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
