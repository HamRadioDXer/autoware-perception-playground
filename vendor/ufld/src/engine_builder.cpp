#include "ufldv2/int8_calibrator.hpp"

#include <NvInfer.h>
#include <NvInferVersion.h>
#include <NvOnnxParser.h>

#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>

namespace {

class Logger final : public nvinfer1::ILogger {
 public:
  explicit Logger(bool verbose) : verbose_(verbose) {}
  void log(Severity severity, const char* message) noexcept override {
    if (verbose_ || severity <= Severity::kINFO) {
      std::cerr << "[TensorRT] " << (message == nullptr ? "" : message) << '\n';
    }
  }
 private:
  bool verbose_;
};

enum class Precision { kFp32, kFp16, kInt8 };

struct Options {
  std::string onnx_path;
  std::string engine_path;
  std::string calibration_data;
  std::string calibration_cache;
  Precision precision = Precision::kFp16;
  std::size_t workspace_mib = 512;
  int calibration_samples = 200;
  int calibration_stride = 4;
  int dla_core = -1;
  int builder_optimization_level = 0;
  int max_threads = 2;
  int max_aux_streams = 0;
  bool verbose = false;
};

const char* PrecisionName(Precision precision) {
  switch (precision) {
    case Precision::kFp32:
      return "FP32";
    case Precision::kFp16:
      return "FP16";
    case Precision::kInt8:
      return "INT8";
  }
  return "unknown";
}

void PrintUsage(const char* program) {
  std::cerr
      << "Usage: " << program
      << " --onnx MODEL.onnx --engine MODEL.engine\n"
         "       [--fp32 | --fp16 | --int8] [--workspace-mib 512]\n"
         "       [--builder-optimization-level 0..5] [--dla-core N]\n"
         "       [--max-threads N] [--max-aux-streams N] [--verbose]\n"
         "INT8: [--calibration-data IMAGE_OR_DIRECTORY]"
         " [--calibration-cache FILE]\n"
         "      [--calibration-samples 200] [--calibration-stride 4]\n";
}

Options ParseOptions(int argc, char** argv) {
  Options options;
  for (int index = 1; index < argc; ++index) {
    const std::string argument = argv[index];
    if (argument == "--onnx" && index + 1 < argc) {
      options.onnx_path = argv[++index];
    } else if (argument == "--engine" && index + 1 < argc) {
      options.engine_path = argv[++index];
    } else if (argument == "--fp32") {
      options.precision = Precision::kFp32;
    } else if (argument == "--fp16") {
      options.precision = Precision::kFp16;
    } else if (argument == "--int8") {
      options.precision = Precision::kInt8;
    } else if (argument == "--workspace-mib" && index + 1 < argc) {
      options.workspace_mib = std::stoull(argv[++index]);
    } else if (argument == "--builder-optimization-level" &&
               index + 1 < argc) {
      options.builder_optimization_level = std::stoi(argv[++index]);
    } else if (argument == "--max-threads" && index + 1 < argc) {
      options.max_threads = std::stoi(argv[++index]);
    } else if (argument == "--max-aux-streams" && index + 1 < argc) {
      options.max_aux_streams = std::stoi(argv[++index]);
    } else if (argument == "--verbose") {
      options.verbose = true;
    } else if (argument == "--calibration-data" && index + 1 < argc) {
      options.calibration_data = argv[++index];
    } else if (argument == "--calibration-cache" && index + 1 < argc) {
      options.calibration_cache = argv[++index];
    } else if (argument == "--calibration-samples" && index + 1 < argc) {
      options.calibration_samples = std::stoi(argv[++index]);
    } else if (argument == "--calibration-stride" && index + 1 < argc) {
      options.calibration_stride = std::stoi(argv[++index]);
    } else if (argument == "--dla-core" && index + 1 < argc) {
      options.dla_core = std::stoi(argv[++index]);
    } else if (argument == "--help" || argument == "-h") {
      PrintUsage(argv[0]);
      std::exit(0);
    } else {
      throw std::invalid_argument("Unknown or incomplete argument: " + argument);
    }
  }
  if (options.onnx_path.empty() || options.engine_path.empty()) {
    throw std::invalid_argument("Both --onnx and --engine are required");
  }
  if (options.max_threads < 0 || options.max_threads > 64 || options.max_aux_streams < -1 || options.max_aux_streams > 32) {
    throw std::invalid_argument("Invalid thread/auxiliary stream limits");
  }
  if (options.workspace_mib == 0) {
    throw std::invalid_argument("--workspace-mib must be positive");
  }
  if (options.builder_optimization_level < 0 ||
      options.builder_optimization_level > 5) {
    throw std::invalid_argument(
        "--builder-optimization-level must be between 0 and 5");
  }
  if (options.calibration_samples <= 0 || options.calibration_stride <= 0) {
    throw std::invalid_argument(
        "Calibration sample count and stride must be positive");
  }
  if (options.precision == Precision::kInt8) {
    if (options.calibration_cache.empty()) {
      options.calibration_cache = options.engine_path + ".calibration.cache";
    }
    if (options.calibration_data.empty() &&
        !std::filesystem::exists(options.calibration_cache)) {
      throw std::invalid_argument(
          "INT8 requires --calibration-data or an existing calibration cache");
    }
  }
  return options;
}

}  // namespace

int main(int argc, char** argv) {
  try {
    const auto options = ParseOptions(argc, argv);
    Logger logger(options.verbose);
    std::unique_ptr<nvinfer1::IBuilder> builder(
        nvinfer1::createInferBuilder(logger));
    if (!builder) {
      throw std::runtime_error("Failed to create TensorRT builder");
    }

#if NV_TENSORRT_MAJOR < 10
    constexpr auto kNetworkFlags =
        1U << static_cast<unsigned int>(
            nvinfer1::NetworkDefinitionCreationFlag::kEXPLICIT_BATCH);
#else
    constexpr std::uint32_t kNetworkFlags = 0U;
#endif
    std::unique_ptr<nvinfer1::INetworkDefinition> network(
        builder->createNetworkV2(kNetworkFlags));
    if (!network) {
      throw std::runtime_error("Failed to create TensorRT network");
    }
    std::unique_ptr<nvonnxparser::IParser> parser(
        nvonnxparser::createParser(*network, logger));
    std::unique_ptr<nvinfer1::IBuilderConfig> config(
        builder->createBuilderConfig());
    if (!parser || !config) {
      throw std::runtime_error("Failed to create TensorRT build objects");
    }

    if (!parser->parseFromFile(options.onnx_path.c_str(),
                               static_cast<int>(
                                   nvinfer1::ILogger::Severity::kWARNING))) {
      std::cerr << "ONNX parser reported " << parser->getNbErrors()
                << " error(s):\n";
      for (int index = 0; index < parser->getNbErrors(); ++index) {
        std::cerr << "  " << parser->getError(index)->desc() << '\n';
      }
      throw std::runtime_error("Could not parse ONNX model");
    }
    if (network->getNbInputs() != 1) {
      throw std::runtime_error("UFLDv2 engine builder expects exactly one input");
    }

    config->setMemoryPoolLimit(nvinfer1::MemoryPoolType::kWORKSPACE,
                               options.workspace_mib * 1024ULL * 1024ULL);
#if NV_TENSORRT_MAJOR > 8 || \
    (NV_TENSORRT_MAJOR == 8 && NV_TENSORRT_MINOR >= 6)
    config->setBuilderOptimizationLevel(options.builder_optimization_level);
    if (options.max_threads > 0) builder->setMaxThreads(options.max_threads);
    if (options.max_aux_streams >= 0) config->setMaxAuxStreams(options.max_aux_streams);
#else
    if (options.builder_optimization_level != 3) {
      std::cerr << "TensorRT " << NV_TENSORRT_MAJOR << '.'
                << NV_TENSORRT_MINOR
                << " does not expose builder optimization levels; ignoring "
                << options.builder_optimization_level << "\n";
    }
#endif

    std::unique_ptr<ufldv2::Int8Calibrator> calibrator;
    if (options.precision == Precision::kFp16) {
      if (!builder->platformHasFastFp16()) {
        std::cerr << "Warning: this device does not report fast FP16 support\n";
      }
      config->setFlag(nvinfer1::BuilderFlag::kFP16);
      // Preprocessing writes half directly to the input binding. This halves
      // input-tensor bandwidth and avoids a TensorRT FP32-to-FP16 conversion.
      network->getInput(0)->setType(nvinfer1::DataType::kHALF);
    } else if (options.precision == Precision::kInt8) {
      if (!builder->platformHasFastInt8()) {
        std::cerr << "Warning: this device does not report fast INT8 support\n";
      }
      config->setFlag(nvinfer1::BuilderFlag::kINT8);
      // Let unsupported INT8 layers use FP16 kernels on Jetson GPUs and DLA.
      config->setFlag(nvinfer1::BuilderFlag::kFP16);
      calibrator = std::make_unique<ufldv2::Int8Calibrator>(
          options.calibration_data, options.calibration_cache,
          options.calibration_samples, options.calibration_stride);
      config->setInt8Calibrator(calibrator.get());
    }

    if (options.dla_core >= 0) {
      const int dla_cores = builder->getNbDLACores();
      if (options.dla_core >= dla_cores) {
        throw std::invalid_argument(
            "Requested DLA core " + std::to_string(options.dla_core) +
            ", but this device reports " + std::to_string(dla_cores));
      }
      if (options.precision == Precision::kFp32) {
        throw std::invalid_argument("DLA requires FP16 or INT8 precision");
      }
      config->setDefaultDeviceType(nvinfer1::DeviceType::kDLA);
      config->setDLACore(options.dla_core);
      config->setFlag(nvinfer1::BuilderFlag::kGPU_FALLBACK);
    }

    if (const auto parent =
            std::filesystem::path(options.engine_path).parent_path();
        !parent.empty()) {
      std::filesystem::create_directories(parent);
    }
    std::cerr << "Building " << PrecisionName(options.precision)
              << " TensorRT engine with optimization level "
              << options.builder_optimization_level;
    if (options.dla_core >= 0) {
      std::cerr << " on DLA core " << options.dla_core << " (GPU fallback)";
    }
    std::cerr << ", workspace " << options.workspace_mib << " MiB, max threads "
              << options.max_threads << ", max auxiliary streams " << options.max_aux_streams
              << ". This can take several minutes...\n";

    std::unique_ptr<nvinfer1::IHostMemory> serialized(
        builder->buildSerializedNetwork(*network, *config));
    if (!serialized) {
      const auto suffix = calibrator && !calibrator->last_error().empty()
                              ? ": " + calibrator->last_error()
                              : std::string();
      throw std::runtime_error("TensorRT engine build failed" + suffix);
    }

    std::ofstream output(options.engine_path,
                         std::ios::binary | std::ios::trunc);
    if (!output) {
      throw std::runtime_error("Cannot create engine file: " +
                               options.engine_path);
    }
    output.write(static_cast<const char*>(serialized->data()),
                 static_cast<std::streamsize>(serialized->size()));
    if (!output) {
      throw std::runtime_error("Failed while writing engine file");
    }
    std::cout << "Engine written to " << options.engine_path << " ("
              << serialized->size() << " bytes)\n";
    if (calibrator) {
      std::cout << "INT8 calibration samples consumed: "
                << calibrator->samples_used() << ", cache: "
                << options.calibration_cache << '\n';
    }
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "Error: " << error.what() << '\n';
    PrintUsage(argv[0]);
    return 1;
  }
}
