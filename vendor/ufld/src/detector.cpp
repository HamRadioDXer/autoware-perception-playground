#include "ufldv2/detector.hpp"
#include "ufldv2/preprocess.hpp"

#include <opencv2/imgproc.hpp>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iterator>
#include <limits>
#include <numeric>
#include <sstream>
#include <stdexcept>
#include <utility>

namespace ufldv2 {
namespace {

void CheckCuda(cudaError_t status, const char* operation) {
  if (status != cudaSuccess) {
    throw std::runtime_error(std::string(operation) + ": " +
                             cudaGetErrorString(status));
  }
}

std::size_t Volume(const nvinfer1::Dims& dims) {
  std::size_t result = 1;
  for (int index = 0; index < dims.nbDims; ++index) {
    if (dims.d[index] <= 0) {
      throw std::runtime_error("Only static TensorRT tensor shapes are supported");
    }
    result *= static_cast<std::size_t>(dims.d[index]);
  }
  return result;
}

std::size_t GridOffset(int grid, int anchor, int lane, int anchor_count,
                       int lane_count) {
  return static_cast<std::size_t>(
      (grid * anchor_count + anchor) * lane_count + lane);
}

float RefinedGridIndex(const std::vector<float>& tensor, int grid_count,
                       int anchor_count, int lane, int anchor, int lane_count,
                       int local_width) {
  int center = 0;
  float center_value = tensor.at(
      GridOffset(0, anchor, lane, anchor_count, lane_count));
  for (int grid = 1; grid < grid_count; ++grid) {
    const float value = tensor.at(
        GridOffset(grid, anchor, lane, anchor_count, lane_count));
    if (value > center_value) {
      center = grid;
      center_value = value;
    }
  }
  const int lower = std::max(0, center - local_width);
  const int upper = std::min(grid_count - 1, center + local_width);
  float maximum = -std::numeric_limits<float>::infinity();
  for (int grid = lower; grid <= upper; ++grid) {
    maximum = std::max(
        maximum,
        tensor.at(GridOffset(grid, anchor, lane, anchor_count, lane_count)));
  }

  float numerator = 0.0F;
  float denominator = 0.0F;
  for (int grid = lower; grid <= upper; ++grid) {
    const float weight = std::exp(
        tensor.at(GridOffset(grid, anchor, lane, anchor_count, lane_count)) -
        maximum);
    numerator += weight * static_cast<float>(grid);
    denominator += weight;
  }
  if (denominator <= 0.0F) {
    return static_cast<float>(center);
  }
  return numerator / denominator;
}

bool ExistsAt(const std::vector<float>& tensor,
              int anchor_count,
              int anchor_index,
              int lane_index,
              int lane_count) {
  const auto absent_offset = static_cast<std::size_t>(
      anchor_index * lane_count + lane_index);
  const auto present_offset = static_cast<std::size_t>(
      (anchor_count + anchor_index) * lane_count + lane_index);
  return tensor.at(present_offset) > tensor.at(absent_offset);
}

void ValidateOutputSize(const std::unordered_map<std::string, std::vector<float>>& outputs,
                        const std::string& name,
                        std::size_t expected) {
  const auto iterator = outputs.find(name);
  if (iterator == outputs.end()) {
    throw std::runtime_error("TensorRT engine is missing output tensor: " + name);
  }
  if (iterator->second.size() != expected) {
    std::ostringstream message;
    message << "Unexpected " << name << " size: got " << iterator->second.size()
            << ", expected " << expected;
    throw std::runtime_error(message.str());
  }
}

}  // namespace

class Detector::Logger final : public nvinfer1::ILogger {
 public:
  void log(Severity severity, const char* message) noexcept override {
    if (severity <= Severity::kWARNING) {
      // TensorRT errors are retained without adding a logging dependency.
      last_message_ = message == nullptr ? "" : message;
    }
  }

  const std::string& last_message() const { return last_message_; }

 private:
  std::string last_message_;
};

std::vector<Lane> DecodeLanes(
    const std::unordered_map<std::string, std::vector<float>>& outputs,
    int original_width,
    int original_height,
    const ModelConfig& config) {
  if (original_width <= 0 || original_height <= 0) {
    throw std::invalid_argument("Original image dimensions must be positive");
  }

  const auto row_location_size = static_cast<std::size_t>(
      config.num_grid_row * config.num_row * config.num_lanes);
  const auto column_location_size = static_cast<std::size_t>(
      config.num_grid_col * config.num_col * config.num_lanes);
  const auto row_existence_size = static_cast<std::size_t>(
      2 * config.num_row * config.num_lanes);
  const auto column_existence_size = static_cast<std::size_t>(
      2 * config.num_col * config.num_lanes);
  ValidateOutputSize(outputs, "loc_row", row_location_size);
  ValidateOutputSize(outputs, "loc_col", column_location_size);
  ValidateOutputSize(outputs, "exist_row", row_existence_size);
  ValidateOutputSize(outputs, "exist_col", column_existence_size);

  const auto& loc_row = outputs.at("loc_row");
  const auto& loc_col = outputs.at("loc_col");
  const auto& exist_row = outputs.at("exist_row");
  const auto& exist_col = outputs.at("exist_col");
  std::vector<Lane> lanes;

  for (const int lane_index : {1, 2}) {
    int valid_count = 0;
    for (int anchor = 0; anchor < config.num_row; ++anchor) {
      valid_count += ExistsAt(exist_row, config.num_row, anchor, lane_index,
                              config.num_lanes)
                         ? 1
                         : 0;
    }
    if (valid_count <= config.num_row / 2) {
      continue;
    }

    Lane lane;
    lane.id = lane_index;
    for (int anchor = 0; anchor < config.num_row; ++anchor) {
      if (!ExistsAt(exist_row, config.num_row, anchor, lane_index,
                    config.num_lanes)) {
        continue;
      }
      const float grid =
          RefinedGridIndex(loc_row, config.num_grid_row, config.num_row,
                           lane_index, anchor, config.num_lanes,
                           config.local_width) +
          0.5F;
      const float x = grid / static_cast<float>(config.num_grid_row - 1) *
                      static_cast<float>(original_width);
      const float row_fraction = 0.42F +
          (1.0F - 0.42F) * static_cast<float>(anchor) /
              static_cast<float>(config.num_row - 1);
      lane.points.push_back(
          {x, row_fraction * static_cast<float>(original_height)});
    }
    lanes.push_back(std::move(lane));
  }

  for (const int lane_index : {0, 3}) {
    int valid_count = 0;
    for (int anchor = 0; anchor < config.num_col; ++anchor) {
      valid_count += ExistsAt(exist_col, config.num_col, anchor, lane_index,
                              config.num_lanes)
                         ? 1
                         : 0;
    }
    if (valid_count <= config.num_col / 4) {
      continue;
    }

    Lane lane;
    lane.id = lane_index;
    for (int anchor = 0; anchor < config.num_col; ++anchor) {
      if (!ExistsAt(exist_col, config.num_col, anchor, lane_index,
                    config.num_lanes)) {
        continue;
      }
      const float grid =
          RefinedGridIndex(loc_col, config.num_grid_col, config.num_col,
                           lane_index, anchor, config.num_lanes,
                           config.local_width) +
          0.5F;
      const float column_fraction = static_cast<float>(anchor) /
                                    static_cast<float>(config.num_col - 1);
      const float y = grid / static_cast<float>(config.num_grid_col - 1) *
                      static_cast<float>(original_height);
      lane.points.push_back(
          {column_fraction * static_cast<float>(original_width), y});
    }
    lanes.push_back(std::move(lane));
  }

  return lanes;
}

Detector::Detector(const std::string& engine_path, ModelConfig config)
    : config_(config), logger_(std::make_unique<Logger>()) {
  LoadEngine(engine_path);
}

Detector::~Detector() {
  DestroyCudaGraph();
  for (auto& [name, buffer] : buffers_) {
    (void)name;
    if (buffer.pointer != nullptr) {
      cudaFree(buffer.pointer);
    }
    if (buffer.host_pointer != nullptr) {
      cudaFreeHost(buffer.host_pointer);
    }
  }
  if (device_image_ != nullptr && !integrated_gpu_) {
    cudaFree(device_image_);
  }
  if (host_image_ != nullptr) {
    cudaFreeHost(host_image_);
  }
  for (cudaEvent_t event : {preprocess_start_, preprocess_end_, inference_end_,
                            transfer_end_}) {
    if (event != nullptr) {
      cudaEventDestroy(event);
    }
  }
  if (stream_ != nullptr) {
    cudaStreamDestroy(stream_);
  }
}

void Detector::DestroyCudaGraph() {
  for (cudaGraphExec_t* executable : {&preprocess_graph_exec_,
                                      &inference_graph_exec_,
                                      &transfer_graph_exec_}) {
    if (*executable != nullptr) {
      cudaGraphExecDestroy(*executable);
      *executable = nullptr;
    }
  }
  for (cudaGraph_t* graph :
       {&preprocess_graph_, &inference_graph_, &transfer_graph_}) {
    if (*graph != nullptr) {
      cudaGraphDestroy(*graph);
      *graph = nullptr;
    }
  }
  graph_source_width_ = 0;
  graph_source_height_ = 0;
  pipeline_warmed_up_ = false;
}

void Detector::LoadEngine(const std::string& engine_path) {
  std::ifstream stream(engine_path, std::ios::binary);
  if (!stream) {
    throw std::runtime_error("Cannot open TensorRT engine: " + engine_path);
  }
  const std::vector<char> bytes((std::istreambuf_iterator<char>(stream)),
                                std::istreambuf_iterator<char>());
  if (bytes.empty()) {
    throw std::runtime_error("TensorRT engine is empty: " + engine_path);
  }

  runtime_.reset(nvinfer1::createInferRuntime(*logger_));
  if (!runtime_) {
    throw std::runtime_error("Failed to create TensorRT runtime");
  }
  engine_.reset(runtime_->deserializeCudaEngine(bytes.data(), bytes.size()));
  if (!engine_) {
    throw std::runtime_error("Failed to deserialize TensorRT engine: " +
                             logger_->last_message());
  }
  context_.reset(engine_->createExecutionContext());
  if (!context_) {
    throw std::runtime_error("Failed to create TensorRT execution context");
  }
  CheckCuda(cudaStreamCreate(&stream_), "cudaStreamCreate");
  CheckCuda(cudaEventCreate(&preprocess_start_), "cudaEventCreate");
  CheckCuda(cudaEventCreate(&preprocess_end_), "cudaEventCreate");
  CheckCuda(cudaEventCreate(&inference_end_), "cudaEventCreate");
  CheckCuda(cudaEventCreate(&transfer_end_), "cudaEventCreate");

  int device = 0;
  CheckCuda(cudaGetDevice(&device), "cudaGetDevice");
  cudaDeviceProp device_properties{};
  CheckCuda(cudaGetDeviceProperties(&device_properties, device),
            "cudaGetDeviceProperties");
  integrated_gpu_ = device_properties.integrated != 0;

  for (int index = 0; index < engine_->getNbIOTensors(); ++index) {
    const char* raw_name = engine_->getIOTensorName(index);
    const std::string name = raw_name == nullptr ? "" : raw_name;
    if (name.empty()) {
      throw std::runtime_error("TensorRT engine contains an unnamed IO tensor");
    }
    const auto data_type = engine_->getTensorDataType(name.c_str());
    const bool is_input =
        engine_->getTensorIOMode(name.c_str()) == nvinfer1::TensorIOMode::kINPUT;
    if ((!is_input && data_type != nvinfer1::DataType::kFLOAT) ||
        (is_input && data_type != nvinfer1::DataType::kFLOAT &&
         data_type != nvinfer1::DataType::kHALF)) {
      throw std::runtime_error(
          "Supported TensorRT IO types are FP16/FP32 input and FP32 output; tensor " +
          name + " uses another type");
    }
    const auto element_count = Volume(engine_->getTensorShape(name.c_str()));
    DeviceBuffer buffer;
    buffer.bytes = element_count *
                   (data_type == nvinfer1::DataType::kHALF ? sizeof(std::uint16_t)
                                                           : sizeof(float));
    CheckCuda(cudaMalloc(&buffer.pointer, buffer.bytes), "cudaMalloc");
    if (!context_->setTensorAddress(name.c_str(), buffer.pointer)) {
      cudaFree(buffer.pointer);
      throw std::runtime_error("Failed to bind TensorRT tensor: " + name);
    }
    buffers_.emplace(name, buffer);

    if (is_input) {
      if (!input_name_.empty()) {
        throw std::runtime_error("Only one input tensor is supported");
      }
      input_name_ = name;
      input_is_fp16_ = data_type == nvinfer1::DataType::kHALF;
    } else {
      CheckCuda(cudaHostAlloc(&buffer.host_pointer, buffer.bytes,
                              cudaHostAllocDefault),
                "cudaHostAlloc output");
      buffers_.at(name).host_pointer = buffer.host_pointer;
      host_outputs_.emplace(name, std::vector<float>(element_count));
    }
  }
  if (input_name_.empty()) {
    throw std::runtime_error("TensorRT engine has no input tensor");
  }
  const auto expected_elements = static_cast<std::size_t>(
      3 * config_.input_height * config_.input_width);
  const auto input_element_bytes = input_is_fp16_ ? sizeof(std::uint16_t)
                                                  : sizeof(float);
  if (buffers_.at(input_name_).bytes != expected_elements * input_element_bytes) {
    throw std::runtime_error("TensorRT engine input shape does not match 1x3x320x1600");
  }
}

void Detector::EnsureImageBuffer(std::size_t bytes) {
  if (bytes <= image_capacity_) {
    return;
  }
  // Captured memcpy/kernel nodes retain the old image pointers.
  DestroyCudaGraph();
  if (device_image_ != nullptr && !integrated_gpu_) {
    CheckCuda(cudaFree(device_image_), "cudaFree old image device buffer");
  }
  device_image_ = nullptr;
  if (host_image_ != nullptr) {
    CheckCuda(cudaFreeHost(host_image_), "cudaFreeHost old image buffer");
  }
  host_image_ = nullptr;

  const unsigned int flags = integrated_gpu_ ? cudaHostAllocMapped
                                              : cudaHostAllocDefault;
  CheckCuda(cudaHostAlloc(reinterpret_cast<void**>(&host_image_), bytes, flags),
            "cudaHostAlloc image");
  if (integrated_gpu_) {
    CheckCuda(cudaHostGetDevicePointer(
                  reinterpret_cast<void**>(&device_image_), host_image_, 0),
              "cudaHostGetDevicePointer image");
  } else {
    CheckCuda(cudaMalloc(reinterpret_cast<void**>(&device_image_), bytes),
              "cudaMalloc image");
  }
  image_capacity_ = bytes;
}

void Detector::StageImage(const cv::Mat& bgr_image) {
  if (bgr_image.empty() || bgr_image.channels() != 3) {
    throw std::invalid_argument("Input must be a non-empty three-channel BGR image");
  }

  const auto row_bytes = static_cast<std::size_t>(bgr_image.cols * 3);
  const auto image_bytes = row_bytes * static_cast<std::size_t>(bgr_image.rows);
  EnsureImageBuffer(image_bytes);
  if (bgr_image.isContinuous() && bgr_image.step == row_bytes) {
    std::memcpy(host_image_, bgr_image.data, image_bytes);
  } else {
    for (int row = 0; row < bgr_image.rows; ++row) {
      std::memcpy(host_image_ + static_cast<std::size_t>(row) * row_bytes,
                  bgr_image.ptr(row), row_bytes);
    }
  }
}

void Detector::EnqueuePreprocess(int source_width, int source_height,
                                 int source_stride) {
  const auto image_bytes = static_cast<std::size_t>(source_stride) *
                           static_cast<std::size_t>(source_height);
  if (!integrated_gpu_) {
    CheckCuda(cudaMemcpyAsync(device_image_, host_image_, image_bytes,
                              cudaMemcpyHostToDevice, stream_),
              "cudaMemcpyAsync image");
  }
  CheckCuda(LaunchPreprocess(
                device_image_, source_width, source_height, source_stride,
                buffers_.at(input_name_).pointer,
                config_.input_width, config_.input_height, config_.crop_ratio,
                input_is_fp16_, stream_),
            "LaunchPreprocess");
}

void Detector::EnqueueInference() {
  if (!context_->enqueueV3(stream_)) {
    throw std::runtime_error("TensorRT enqueueV3 failed: " + logger_->last_message());
  }
}

void Detector::EnqueueTransfer() {
  for (auto& [name, output] : host_outputs_) {
    (void)output;
    CheckCuda(cudaMemcpyAsync(buffers_.at(name).host_pointer,
                              buffers_.at(name).pointer,
                              buffers_.at(name).bytes, cudaMemcpyDeviceToHost,
                              stream_),
              "cudaMemcpyAsync output");
  }
}

void Detector::CaptureCudaGraphs(int source_width, int source_height,
                                 int source_stride) {
  const auto capture = [this](auto operation, cudaGraph_t* graph,
                              cudaGraphExec_t* executable,
                              const char* label) {
    CheckCuda(cudaStreamBeginCapture(stream_, cudaStreamCaptureModeThreadLocal),
              "cudaStreamBeginCapture");
    operation();
    CheckCuda(cudaStreamEndCapture(stream_, graph), "cudaStreamEndCapture");
#if CUDART_VERSION >= 12000
    CheckCuda(cudaGraphInstantiate(executable, *graph, 0), label);
#else
    CheckCuda(cudaGraphInstantiate(executable, *graph, nullptr, nullptr, 0),
              label);
#endif
  };
  capture([this, source_width, source_height, source_stride]() {
            EnqueuePreprocess(source_width, source_height, source_stride);
          },
          &preprocess_graph_, &preprocess_graph_exec_,
          "cudaGraphInstantiate preprocess");
  capture([this]() { EnqueueInference(); }, &inference_graph_,
          &inference_graph_exec_, "cudaGraphInstantiate inference");
  capture([this]() { EnqueueTransfer(); }, &transfer_graph_,
          &transfer_graph_exec_, "cudaGraphInstantiate transfer");
}

Detection Detector::Infer(const cv::Mat& bgr_image) {
  const auto total_start = std::chrono::steady_clock::now();
  const bool shape_changed =
      graph_source_width_ != bgr_image.cols ||
      graph_source_height_ != bgr_image.rows;
  if (shape_changed &&
      (preprocess_graph_exec_ != nullptr || pipeline_warmed_up_)) {
    DestroyCudaGraph();
  }
  StageImage(bgr_image);
  const int source_stride = bgr_image.cols * 3;

  if (pipeline_warmed_up_ && preprocess_graph_exec_ == nullptr) {
    CaptureCudaGraphs(bgr_image.cols, bgr_image.rows, source_stride);
  }

  CheckCuda(cudaEventRecord(preprocess_start_, stream_),
            "cudaEventRecord preprocess start");
  if (preprocess_graph_exec_ != nullptr) {
    CheckCuda(cudaGraphLaunch(preprocess_graph_exec_, stream_),
              "cudaGraphLaunch preprocess");
  } else {
    EnqueuePreprocess(bgr_image.cols, bgr_image.rows, source_stride);
  }
  CheckCuda(cudaEventRecord(preprocess_end_, stream_),
            "cudaEventRecord preprocess end");
  if (inference_graph_exec_ != nullptr) {
    CheckCuda(cudaGraphLaunch(inference_graph_exec_, stream_),
              "cudaGraphLaunch inference");
  } else {
    EnqueueInference();
  }
  CheckCuda(cudaEventRecord(inference_end_, stream_),
            "cudaEventRecord inference end");
  if (transfer_graph_exec_ != nullptr) {
    CheckCuda(cudaGraphLaunch(transfer_graph_exec_, stream_),
              "cudaGraphLaunch transfer");
  } else {
    EnqueueTransfer();
  }
  CheckCuda(cudaEventRecord(transfer_end_, stream_),
            "cudaEventRecord transfer end");
  if (!pipeline_warmed_up_) {
    pipeline_warmed_up_ = true;
    graph_source_width_ = bgr_image.cols;
    graph_source_height_ = bgr_image.rows;
  }
  CheckCuda(cudaStreamSynchronize(stream_), "cudaStreamSynchronize");

  Detection detection;
  float elapsed_ms = 0.0F;
  CheckCuda(cudaEventElapsedTime(&elapsed_ms, preprocess_start_, preprocess_end_),
            "cudaEventElapsedTime preprocess");
  detection.preprocess_ms = elapsed_ms;
  CheckCuda(cudaEventElapsedTime(&elapsed_ms, preprocess_end_, inference_end_),
            "cudaEventElapsedTime inference");
  detection.inference_ms = elapsed_ms;
  CheckCuda(cudaEventElapsedTime(&elapsed_ms, inference_end_, transfer_end_),
            "cudaEventElapsedTime transfer");
  detection.transfer_ms = elapsed_ms;
  for (auto& [name, output] : host_outputs_) {
    std::memcpy(output.data(), buffers_.at(name).host_pointer,
                buffers_.at(name).bytes);
  }
  const auto postprocess_start = std::chrono::steady_clock::now();
  detection.lanes = DecodeLanes(host_outputs_, bgr_image.cols, bgr_image.rows,
                                config_);
  const auto postprocess_end = std::chrono::steady_clock::now();
  detection.postprocess_ms = std::chrono::duration<double, std::milli>(
                                 postprocess_end - postprocess_start)
                                 .count();
  detection.end_to_end_ms = std::chrono::duration<double, std::milli>(
                                postprocess_end - total_start)
                                .count();
  return detection;
}

cv::Mat Detector::Render(const cv::Mat& bgr_image,
                         const Detection& detection) const {
  cv::Mat rendered = bgr_image.clone();
  const cv::Scalar colors[] = {
      {0, 255, 255}, {0, 255, 0}, {255, 128, 0}, {255, 0, 255}};
  for (std::size_t lane_index = 0; lane_index < detection.lanes.size();
       ++lane_index) {
    std::vector<cv::Point> points;
    points.reserve(detection.lanes[lane_index].points.size());
    for (const auto& point : detection.lanes[lane_index].points) {
      points.emplace_back(static_cast<int>(std::lround(point.x)),
                          static_cast<int>(std::lround(point.y)));
    }
    if (points.size() >= 2) {
      cv::polylines(rendered, points, false,
                    colors[lane_index % (sizeof(colors) / sizeof(colors[0]))],
                    4, cv::LINE_AA);
    }
    for (const auto& point : points) {
      cv::circle(rendered, point, 3,
                 colors[lane_index % (sizeof(colors) / sizeof(colors[0]))],
                 cv::FILLED, cv::LINE_AA);
    }
  }
  std::ostringstream label;
  label.precision(2);
  label << std::fixed << "E2E " << detection.end_to_end_ms << " ms | TRT "
        << detection.inference_ms << " ms | " << detection.lanes.size()
        << " lanes";
  cv::putText(rendered, label.str(), {24, 40}, cv::FONT_HERSHEY_SIMPLEX,
              0.9, {0, 0, 0}, 4, cv::LINE_AA);
  cv::putText(rendered, label.str(), {24, 40}, cv::FONT_HERSHEY_SIMPLEX,
              0.9, {255, 255, 255}, 2, cv::LINE_AA);
  return rendered;
}

}  // namespace ufldv2
