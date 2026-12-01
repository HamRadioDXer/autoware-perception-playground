#include "ufldv2/int8_calibrator.hpp"

#include "ufldv2/preprocess.hpp"

#include <opencv2/imgcodecs.hpp>
#include <opencv2/videoio.hpp>

#include <algorithm>
#include <cstring>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <system_error>

namespace ufldv2 {
namespace {

constexpr int kInputWidth = 1600;
constexpr int kInputHeight = 320;
constexpr float kCropRatio = 0.6F;

bool IsImage(const std::filesystem::path& path) {
  const auto extension = path.extension().string();
  return extension == ".jpg" || extension == ".jpeg" || extension == ".png" ||
         extension == ".bmp" || extension == ".webp";
}

bool IsVideo(const std::filesystem::path& path) {
  const auto extension = path.extension().string();
  return extension == ".mp4" || extension == ".avi" || extension == ".mov" ||
         extension == ".mkv" || extension == ".m4v";
}

void CheckCuda(cudaError_t status, const char* operation) {
  if (status != cudaSuccess) {
    throw std::runtime_error(std::string(operation) + ": " +
                             cudaGetErrorString(status));
  }
}

}  // namespace

class Int8Calibrator::VideoState {
 public:
  cv::VideoCapture capture;
  cv::Mat frame;
};

Int8Calibrator::Int8Calibrator(const std::filesystem::path& data_path,
                               const std::filesystem::path& cache_path,
                               int max_samples,
                               int frame_stride)
    : cache_path_(cache_path),
      max_samples_(std::max(max_samples, 1)),
      frame_stride_(std::max(frame_stride, 1)),
      video_state_(new VideoState()) {
  DiscoverSources(data_path);
  if (sources_.empty() && !std::filesystem::exists(cache_path_)) {
    throw std::runtime_error("No calibration images or videos found in: " +
                             data_path.string());
  }
  CheckCuda(cudaStreamCreate(&stream_), "cudaStreamCreate calibrator");
  CheckCuda(cudaMalloc(reinterpret_cast<void**>(&device_tensor_),
                       3ULL * kInputWidth * kInputHeight * sizeof(float)),
            "cudaMalloc calibration tensor");
}

Int8Calibrator::~Int8Calibrator() {
  if (device_tensor_ != nullptr) {
    cudaFree(device_tensor_);
  }
  if (device_image_ != nullptr) {
    cudaFree(device_image_);
  }
  if (host_image_ != nullptr) {
    cudaFreeHost(host_image_);
  }
  if (stream_ != nullptr) {
    cudaStreamDestroy(stream_);
  }
  delete video_state_;
}

void Int8Calibrator::DiscoverSources(const std::filesystem::path& data_path) {
  std::error_code error;
  if (std::filesystem::is_regular_file(data_path, error)) {
    if (IsImage(data_path) || IsVideo(data_path)) {
      sources_.push_back(data_path);
    }
  } else if (std::filesystem::is_directory(data_path, error)) {
    for (const auto& entry : std::filesystem::recursive_directory_iterator(
             data_path, std::filesystem::directory_options::skip_permission_denied,
             error)) {
      if (entry.is_regular_file() &&
          (IsImage(entry.path()) || IsVideo(entry.path()))) {
        sources_.push_back(entry.path());
      }
    }
  }
  std::sort(sources_.begin(), sources_.end());
}

bool Int8Calibrator::OpenNextSource() {
  video_state_->capture.release();
  video_state_->frame.release();
  while (source_index_ < sources_.size()) {
    const auto source = sources_[source_index_++];
    current_frame_index_ = 0;
    current_image_consumed_ = false;
    current_source_is_image_ = IsImage(source);
    if (current_source_is_image_) {
      video_state_->frame = cv::imread(source.string(), cv::IMREAD_COLOR);
      if (!video_state_->frame.empty()) {
        return true;
      }
    } else if (video_state_->capture.open(source.string())) {
      return true;
    }
  }
  return false;
}

bool Int8Calibrator::ReadNextFrame() {
  while (true) {
    if ((!current_source_is_image_ && !video_state_->capture.isOpened()) ||
        (current_source_is_image_ &&
         (video_state_->frame.empty() || current_image_consumed_))) {
      if (!OpenNextSource()) {
        return false;
      }
    }
    if (current_source_is_image_) {
      current_image_consumed_ = true;
      return true;
    }
    while (video_state_->capture.read(video_state_->frame)) {
      const bool selected = current_frame_index_ % frame_stride_ == 0;
      ++current_frame_index_;
      if (selected) {
        return true;
      }
    }
    video_state_->capture.release();
  }
}

int32_t Int8Calibrator::getBatchSize() const noexcept { return 1; }

bool Int8Calibrator::getBatch(void* bindings[], const char* names[],
                              int32_t binding_count) noexcept {
  (void)names;
  try {
    if (bindings == nullptr || binding_count != 1 ||
        samples_used_ >= max_samples_ || !ReadNextFrame()) {
      return false;
    }
    const auto& frame = video_state_->frame;
    const auto row_bytes = static_cast<std::size_t>(frame.cols * 3);
    const auto image_bytes = row_bytes * static_cast<std::size_t>(frame.rows);
    if (image_bytes > image_capacity_) {
      if (device_image_ != nullptr) {
        CheckCuda(cudaFree(device_image_), "cudaFree old calibration image");
      }
      if (host_image_ != nullptr) {
        CheckCuda(cudaFreeHost(host_image_), "cudaFreeHost old calibration image");
      }
      CheckCuda(cudaHostAlloc(reinterpret_cast<void**>(&host_image_), image_bytes,
                              cudaHostAllocDefault),
                "cudaHostAlloc calibration image");
      CheckCuda(cudaMalloc(reinterpret_cast<void**>(&device_image_), image_bytes),
                "cudaMalloc calibration image");
      image_capacity_ = image_bytes;
    }
    if (frame.isContinuous() && frame.step == row_bytes) {
      std::memcpy(host_image_, frame.data, image_bytes);
    } else {
      for (int row = 0; row < frame.rows; ++row) {
        std::memcpy(host_image_ + static_cast<std::size_t>(row) * row_bytes,
                    frame.ptr(row), row_bytes);
      }
    }
    CheckCuda(cudaMemcpyAsync(device_image_, host_image_, image_bytes,
                              cudaMemcpyHostToDevice, stream_),
              "cudaMemcpyAsync calibration image");
    CheckCuda(LaunchPreprocess(device_image_, frame.cols, frame.rows,
                               static_cast<int>(row_bytes), device_tensor_,
                               kInputWidth, kInputHeight, kCropRatio, false,
                               stream_),
              "LaunchPreprocess calibration");
    CheckCuda(cudaStreamSynchronize(stream_),
              "cudaStreamSynchronize calibration");
    bindings[0] = device_tensor_;
    ++samples_used_;
    return true;
  } catch (const std::exception& error) {
    last_error_ = error.what();
    return false;
  }
}

const void* Int8Calibrator::readCalibrationCache(std::size_t& length) noexcept {
  length = 0;
  try {
    std::ifstream input(cache_path_, std::ios::binary);
    if (!input) {
      return nullptr;
    }
    cache_.assign(std::istreambuf_iterator<char>(input),
                  std::istreambuf_iterator<char>());
    length = cache_.size();
    return cache_.empty() ? nullptr : cache_.data();
  } catch (...) {
    return nullptr;
  }
}

void Int8Calibrator::writeCalibrationCache(const void* data,
                                           std::size_t length) noexcept {
  try {
    if (const auto parent = cache_path_.parent_path(); !parent.empty()) {
      std::filesystem::create_directories(parent);
    }
    std::ofstream output(cache_path_, std::ios::binary | std::ios::trunc);
    output.write(static_cast<const char*>(data),
                 static_cast<std::streamsize>(length));
  } catch (...) {
    // TensorRT's noexcept callback cannot propagate filesystem errors.
  }
}

}  // namespace ufldv2

