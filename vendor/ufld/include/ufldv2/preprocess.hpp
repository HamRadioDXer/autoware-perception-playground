#pragma once

#include <cuda_runtime_api.h>

#include <cstdint>

namespace ufldv2 {

// Fused bilinear resize, bottom crop, BGR-to-RGB conversion, ImageNet
// normalization and HWC-to-CHW conversion. The output is written directly to
// the TensorRT input buffer, avoiding a full CPU float tensor.
cudaError_t LaunchPreprocess(const std::uint8_t* source,
                             int source_width,
                             int source_height,
                             int source_stride,
                             void* destination,
                             int destination_width,
                             int destination_height,
                             float crop_ratio,
                             bool output_fp16,
                             cudaStream_t stream);

}  // namespace ufldv2

