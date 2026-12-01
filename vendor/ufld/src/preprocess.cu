#include "ufldv2/preprocess.hpp"

#include <cuda_fp16.h>

#include <algorithm>
#include <cmath>
#include <cstdint>

namespace ufldv2 {
namespace {

template <typename Output>
__device__ Output ConvertOutput(float value);

template <>
__device__ float ConvertOutput<float>(float value) {
  return value;
}

template <>
__device__ __half ConvertOutput<__half>(float value) {
  return __float2half_rn(value);
}

__device__ float ReadChannel(const std::uint8_t* source,
                             int stride,
                             int width,
                             int height,
                             int x,
                             int y,
                             int channel) {
  x = max(0, min(x, width - 1));
  y = max(0, min(y, height - 1));
  return static_cast<float>(source[y * stride + x * 3 + channel]);
}

template <typename Output>
__global__ void PreprocessKernel(const std::uint8_t* source,
                                 int source_width,
                                 int source_height,
                                 int source_stride,
                                 Output* destination,
                                 int destination_width,
                                 int destination_height,
                                 int resized_height) {
  const int x = blockIdx.x * blockDim.x + threadIdx.x;
  const int y = blockIdx.y * blockDim.y + threadIdx.y;
  if (x >= destination_width || y >= destination_height) {
    return;
  }

  const int crop_top = resized_height - destination_height;
  const float source_x =
      (static_cast<float>(x) + 0.5F) * static_cast<float>(source_width) /
          static_cast<float>(destination_width) -
      0.5F;
  const float resized_y = static_cast<float>(y + crop_top);
  const float source_y =
      (resized_y + 0.5F) * static_cast<float>(source_height) /
          static_cast<float>(resized_height) -
      0.5F;
  const int x0 = static_cast<int>(floorf(source_x));
  const int y0 = static_cast<int>(floorf(source_y));
  const int x1 = x0 + 1;
  const int y1 = y0 + 1;
  const float x_weight = source_x - static_cast<float>(x0);
  const float y_weight = source_y - static_cast<float>(y0);

  constexpr float means[3] = {0.485F, 0.456F, 0.406F};
  constexpr float inverse_standard_deviations[3] = {
      1.0F / 0.229F, 1.0F / 0.224F, 1.0F / 0.225F};
  const int output_index = y * destination_width + x;
  const int plane_size = destination_width * destination_height;
  for (int rgb_channel = 0; rgb_channel < 3; ++rgb_channel) {
    const int bgr_channel = 2 - rgb_channel;
    const float top_left = ReadChannel(source, source_stride, source_width,
                                       source_height, x0, y0, bgr_channel);
    const float top_right = ReadChannel(source, source_stride, source_width,
                                        source_height, x1, y0, bgr_channel);
    const float bottom_left = ReadChannel(source, source_stride, source_width,
                                          source_height, x0, y1, bgr_channel);
    const float bottom_right = ReadChannel(source, source_stride, source_width,
                                           source_height, x1, y1, bgr_channel);
    const float top = top_left + (top_right - top_left) * x_weight;
    const float bottom = bottom_left + (bottom_right - bottom_left) * x_weight;
    const float pixel = (top + (bottom - top) * y_weight) / 255.0F;
    const float normalized =
        (pixel - means[rgb_channel]) * inverse_standard_deviations[rgb_channel];
    destination[rgb_channel * plane_size + output_index] =
        ConvertOutput<Output>(normalized);
  }
}

}  // namespace

cudaError_t LaunchPreprocess(const std::uint8_t* source,
                             int source_width,
                             int source_height,
                             int source_stride,
                             void* destination,
                             int destination_width,
                             int destination_height,
                             float crop_ratio,
                             bool output_fp16,
                             cudaStream_t stream) {
  if (source == nullptr || destination == nullptr || source_width <= 0 ||
      source_height <= 0 || source_stride < source_width * 3 ||
      destination_width <= 0 || destination_height <= 0 || crop_ratio <= 0.0F ||
      crop_ratio > 1.0F) {
    return cudaErrorInvalidValue;
  }
  const int resized_height =
      static_cast<int>(roundf(static_cast<float>(destination_height) / crop_ratio));
  const dim3 block(32, 8);
  const dim3 grid(
      static_cast<unsigned int>((destination_width + block.x - 1) / block.x),
      static_cast<unsigned int>((destination_height + block.y - 1) / block.y));
  if (output_fp16) {
    PreprocessKernel<<<grid, block, 0, stream>>>(
        source, source_width, source_height, source_stride,
        static_cast<__half*>(destination), destination_width, destination_height,
        resized_height);
  } else {
    PreprocessKernel<<<grid, block, 0, stream>>>(
        source, source_width, source_height, source_stride,
        static_cast<float*>(destination), destination_width, destination_height,
        resized_height);
  }
  return cudaGetLastError();
}

}  // namespace ufldv2

