#pragma once

#include <NvInfer.h>
#include <cuda_runtime_api.h>

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace ufldv2 {

class Int8Calibrator final : public nvinfer1::IInt8EntropyCalibrator2 {
 public:
  Int8Calibrator(const std::filesystem::path& data_path,
                 const std::filesystem::path& cache_path,
                 int max_samples,
                 int frame_stride);
  ~Int8Calibrator() override;

  Int8Calibrator(const Int8Calibrator&) = delete;
  Int8Calibrator& operator=(const Int8Calibrator&) = delete;

  int32_t getBatchSize() const noexcept override;
  bool getBatch(void* bindings[], const char* names[],
                int32_t binding_count) noexcept override;
  const void* readCalibrationCache(std::size_t& length) noexcept override;
  void writeCalibrationCache(const void* data, std::size_t length) noexcept override;

  int samples_used() const { return samples_used_; }
  const std::string& last_error() const { return last_error_; }

 private:
  bool OpenNextSource();
  bool ReadNextFrame();
  void DiscoverSources(const std::filesystem::path& data_path);

  std::filesystem::path cache_path_;
  std::vector<std::filesystem::path> sources_;
  std::size_t source_index_ = 0;
  int max_samples_ = 0;
  int frame_stride_ = 1;
  int samples_used_ = 0;
  int current_frame_index_ = 0;
  bool current_source_is_image_ = false;
  bool current_image_consumed_ = false;
  class VideoState;
  VideoState* video_state_ = nullptr;
  std::uint8_t* host_image_ = nullptr;
  std::uint8_t* device_image_ = nullptr;
  std::size_t image_capacity_ = 0;
  float* device_tensor_ = nullptr;
  cudaStream_t stream_ = nullptr;
  std::vector<char> cache_;
  std::string last_error_;
};

}  // namespace ufldv2

