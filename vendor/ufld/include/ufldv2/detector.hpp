#pragma once

#include <NvInfer.h>
#include <cuda_runtime_api.h>
#include <opencv2/core.hpp>

#include <cstddef>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>

namespace ufldv2 {

struct Point {
  float x = 0.0F;
  float y = 0.0F;
};

struct Lane {
  int id = -1;
  std::vector<Point> points;
};

struct Detection {
  std::vector<Lane> lanes;
  double preprocess_ms = 0.0;
  double inference_ms = 0.0;
  double transfer_ms = 0.0;
  double postprocess_ms = 0.0;
  double end_to_end_ms = 0.0;
};

struct ModelConfig {
  int input_width = 1600;
  int input_height = 320;
  float crop_ratio = 0.6F;
  int num_row = 72;
  int num_col = 81;
  int num_grid_row = 200;
  int num_grid_col = 100;
  int num_lanes = 4;
  int local_width = 1;
};

// Pure CPU post-processing is public so it can be tested independently of CUDA.
std::vector<Lane> DecodeLanes(
    const std::unordered_map<std::string, std::vector<float>>& outputs,
    int original_width,
    int original_height,
    const ModelConfig& config = {});

class Detector {
 public:
  explicit Detector(const std::string& engine_path,
                    ModelConfig config = {});
  ~Detector();

  Detector(const Detector&) = delete;
  Detector& operator=(const Detector&) = delete;

  Detection Infer(const cv::Mat& bgr_image);
  cv::Mat Render(const cv::Mat& bgr_image, const Detection& detection) const;

 private:
  class Logger;

  struct DeviceBuffer {
    void* pointer = nullptr;
    void* host_pointer = nullptr;
    std::size_t bytes = 0;
  };

  void DestroyCudaGraph();
  void EnsureImageBuffer(std::size_t bytes);
  void StageImage(const cv::Mat& bgr_image);
  void EnqueuePreprocess(int source_width, int source_height, int source_stride);
  void EnqueueInference();
  void EnqueueTransfer();
  void CaptureCudaGraphs(int source_width, int source_height, int source_stride);
  void LoadEngine(const std::string& engine_path);

  ModelConfig config_;
  std::unique_ptr<Logger> logger_;
  std::unique_ptr<nvinfer1::IRuntime> runtime_;
  std::unique_ptr<nvinfer1::ICudaEngine> engine_;
  std::unique_ptr<nvinfer1::IExecutionContext> context_;
  cudaStream_t stream_ = nullptr;
  cudaEvent_t preprocess_start_ = nullptr;
  cudaEvent_t preprocess_end_ = nullptr;
  cudaEvent_t inference_end_ = nullptr;
  cudaEvent_t transfer_end_ = nullptr;
  cudaGraph_t preprocess_graph_ = nullptr;
  cudaGraphExec_t preprocess_graph_exec_ = nullptr;
  cudaGraph_t inference_graph_ = nullptr;
  cudaGraphExec_t inference_graph_exec_ = nullptr;
  cudaGraph_t transfer_graph_ = nullptr;
  cudaGraphExec_t transfer_graph_exec_ = nullptr;
  int graph_source_width_ = 0;
  int graph_source_height_ = 0;
  bool pipeline_warmed_up_ = false;
  std::string input_name_;
  bool input_is_fp16_ = false;
  bool integrated_gpu_ = false;
  std::uint8_t* host_image_ = nullptr;
  std::uint8_t* device_image_ = nullptr;
  std::size_t image_capacity_ = 0;
  std::unordered_map<std::string, DeviceBuffer> buffers_;
  std::unordered_map<std::string, std::vector<float>> host_outputs_;
};

}  // namespace ufldv2
