#include "ufldv2/detector.hpp"

#include <opencv2/highgui.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/videoio.hpp>

#include <algorithm>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

struct Options {
  std::string engine_path;
  std::string input_path;
  std::string output_path;
  std::string json_path;
  bool display = false;
  int max_frames = -1;
  int warmup_frames = 10;
};

void PrintUsage(const char* program) {
  std::cerr << "Usage: " << program
            << " --engine MODEL.engine --input IMAGE_OR_VIDEO"
               " [--output FILE] [--json FILE] [--display] [--max-frames N]"
               " [--warmup-frames N]\n";
}

Options ParseOptions(int argc, char** argv) {
  Options options;
  for (int index = 1; index < argc; ++index) {
    const std::string argument = argv[index];
    if (argument == "--engine" && index + 1 < argc) {
      options.engine_path = argv[++index];
    } else if (argument == "--input" && index + 1 < argc) {
      options.input_path = argv[++index];
    } else if (argument == "--output" && index + 1 < argc) {
      options.output_path = argv[++index];
    } else if (argument == "--json" && index + 1 < argc) {
      options.json_path = argv[++index];
    } else if (argument == "--display") {
      options.display = true;
    } else if (argument == "--max-frames" && index + 1 < argc) {
      options.max_frames = std::stoi(argv[++index]);
    } else if (argument == "--warmup-frames" && index + 1 < argc) {
      options.warmup_frames = std::stoi(argv[++index]);
    } else if (argument == "--help" || argument == "-h") {
      PrintUsage(argv[0]);
      std::exit(0);
    } else {
      throw std::invalid_argument("Unknown or incomplete argument: " + argument);
    }
  }
  if (options.engine_path.empty() || options.input_path.empty()) {
    throw std::invalid_argument("Both --engine and --input are required");
  }
  if (options.warmup_frames < 0) {
    throw std::invalid_argument("--warmup-frames cannot be negative");
  }
  return options;
}

void WriteDetectionJson(std::ostream& output,
                        int frame_index,
                        const ufldv2::Detection& detection,
                        bool trailing_comma) {
  output << "    {\"frame\": " << frame_index << ", \"inference_ms\": "
         << std::fixed << std::setprecision(3) << detection.inference_ms
         << ", \"preprocess_ms\": " << detection.preprocess_ms
         << ", \"transfer_ms\": " << detection.transfer_ms
         << ", \"postprocess_ms\": " << detection.postprocess_ms
         << ", \"end_to_end_ms\": " << detection.end_to_end_ms
         << ", \"lanes\": [";
  for (std::size_t lane_index = 0; lane_index < detection.lanes.size();
       ++lane_index) {
    if (lane_index != 0) {
      output << ',';
    }
    output << "{\"id\":" << detection.lanes[lane_index].id
           << ",\"points\":[";
    for (std::size_t point_index = 0;
         point_index < detection.lanes[lane_index].points.size(); ++point_index) {
      if (point_index != 0) {
        output << ',';
      }
      const auto& point = detection.lanes[lane_index].points[point_index];
      output << '[' << std::setprecision(2) << point.x << ',' << point.y << ']';
    }
    output << "]}";
  }
  output << "]}" << (trailing_comma ? "," : "") << '\n';
}

bool LooksLikeImage(const std::string& path) {
  std::string extension = std::filesystem::path(path).extension().string();
  std::transform(extension.begin(), extension.end(), extension.begin(), ::tolower);
  return extension == ".jpg" || extension == ".jpeg" || extension == ".png" ||
         extension == ".bmp" || extension == ".webp";
}

}  // namespace

int main(int argc, char** argv) {
  try {
    const auto options = ParseOptions(argc, argv);
    ufldv2::Detector detector(options.engine_path);
    std::ofstream json;
    if (!options.json_path.empty()) {
      json.open(options.json_path, std::ios::trunc);
      if (!json) {
        throw std::runtime_error("Cannot create JSON output: " + options.json_path);
      }
      json << "{\n  \"frames\": [\n";
    }

    std::vector<double> inference_timings;
    std::vector<double> end_to_end_timings;
    std::vector<double> preprocess_timings;
    std::vector<double> transfer_timings;
    std::vector<double> postprocess_timings;
    if (LooksLikeImage(options.input_path)) {
      const cv::Mat image = cv::imread(options.input_path, cv::IMREAD_COLOR);
      if (image.empty()) {
        throw std::runtime_error("Cannot read input image: " + options.input_path);
      }
      // One warm-up run prevents TensorRT lazy initialization from skewing output.
      detector.Infer(image);
      const auto detection = detector.Infer(image);
      inference_timings.push_back(detection.inference_ms);
      end_to_end_timings.push_back(detection.end_to_end_ms);
      preprocess_timings.push_back(detection.preprocess_ms);
      transfer_timings.push_back(detection.transfer_ms);
      postprocess_timings.push_back(detection.postprocess_ms);
      cv::Mat rendered;
      if (!options.output_path.empty() || options.display) {
        rendered = detector.Render(image, detection);
        if (!options.output_path.empty() &&
            !cv::imwrite(options.output_path, rendered)) {
          throw std::runtime_error("Failed to write output image: " +
                                   options.output_path);
        }
      }
      if (json) {
        WriteDetectionJson(json, 0, detection, false);
      }
      if (options.display) {
        cv::imshow("UFLDv2", rendered);
        cv::waitKey(0);
      }
      std::cout << "Processed image: " << detection.lanes.size()
                << " lanes, TensorRT=" << detection.inference_ms
                << " ms, end-to-end=" << detection.end_to_end_ms << " ms\n";
    } else {
      cv::VideoCapture capture(options.input_path);
      if (!capture.isOpened()) {
        throw std::runtime_error("Cannot open input video: " + options.input_path);
      }
      const int width = static_cast<int>(capture.get(cv::CAP_PROP_FRAME_WIDTH));
      const int height = static_cast<int>(capture.get(cv::CAP_PROP_FRAME_HEIGHT));
      double fps = capture.get(cv::CAP_PROP_FPS);
      if (!(fps > 0.0)) {
        fps = 30.0;
      }
      cv::VideoWriter writer;
      if (!options.output_path.empty()) {
        writer.open(options.output_path,
                    cv::VideoWriter::fourcc('m', 'p', '4', 'v'), fps,
                    cv::Size(width, height));
        if (!writer.isOpened()) {
          throw std::runtime_error("Cannot create output video: " +
                                   options.output_path);
        }
      }

      cv::Mat frame;
      int frame_index = 0;
      bool first_json_frame = true;
      while (capture.read(frame)) {
        if (options.max_frames >= 0 && frame_index >= options.max_frames) {
          break;
        }
        const auto detection = detector.Infer(frame);
        if (frame_index >= options.warmup_frames) {
          inference_timings.push_back(detection.inference_ms);
          end_to_end_timings.push_back(detection.end_to_end_ms);
          preprocess_timings.push_back(detection.preprocess_ms);
          transfer_timings.push_back(detection.transfer_ms);
          postprocess_timings.push_back(detection.postprocess_ms);
        }
        cv::Mat rendered;
        if (writer.isOpened() || options.display) {
          rendered = detector.Render(frame, detection);
        }
        if (writer.isOpened()) {
          writer.write(rendered);
        }
        if (json) {
          if (!first_json_frame) {
            json << ",\n";
          }
          WriteDetectionJson(json, frame_index, detection, false);
          first_json_frame = false;
        }
        if (options.display) {
          cv::imshow("UFLDv2", rendered);
          if ((cv::waitKey(1) & 0xFF) == 'q') {
            break;
          }
        }
        ++frame_index;
      }
      std::cout << "Processed " << frame_index << " frame(s); excluded "
                << std::min(frame_index, options.warmup_frames)
                << " warm-up frame(s) from timing statistics\n";
    }
    if (json) {
      json << "  ]\n}\n";
    }
    if (!inference_timings.empty()) {
      const auto summarize = [](const std::vector<double>& timings) {
        const double average =
            std::accumulate(timings.begin(), timings.end(), 0.0) /
            static_cast<double>(timings.size());
        auto copy = timings;
        std::sort(copy.begin(), copy.end());
        const auto p95_index = static_cast<std::size_t>(
            0.95 * static_cast<double>(copy.size() - 1));
        return std::pair<double, double>{average, copy[p95_index]};
      };
      const auto [inference_mean, inference_p95] =
          summarize(inference_timings);
      const auto [end_to_end_mean, end_to_end_p95] =
          summarize(end_to_end_timings);
      const auto [preprocess_mean, preprocess_p95] =
          summarize(preprocess_timings);
      const auto [transfer_mean, transfer_p95] = summarize(transfer_timings);
      const auto [postprocess_mean, postprocess_p95] =
          summarize(postprocess_timings);
      std::cout << std::fixed << std::setprecision(3)
                << "CUDA preprocess: mean=" << preprocess_mean
                << " ms, p95=" << preprocess_p95 << " ms\n"
                << "TensorRT latency: mean=" << inference_mean
                << " ms, p95=" << inference_p95 << " ms\n"
                << "D2H transfer: mean=" << transfer_mean
                << " ms, p95=" << transfer_p95 << " ms\n"
                << "Postprocess: mean=" << postprocess_mean
                << " ms, p95=" << postprocess_p95 << " ms\n"
                << "End-to-end latency: mean=" << end_to_end_mean
                << " ms, p95=" << end_to_end_p95 << " ms, throughput="
                << (1000.0 / end_to_end_mean) << " FPS\n";
    }
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "Error: " << error.what() << '\n';
    PrintUsage(argv[0]);
    return 1;
  }
}
