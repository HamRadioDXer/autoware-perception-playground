// Link this harness to an unchanged copy of the original renderer, not the
// teaching renderer. It validates sequence-dependent visualization against
// native assets while keeping both implementations' static state isolated.
#include "video.hpp"

using namespace md;

int main(int argc, char **argv) {
  try {
    cv::setNumThreads(1);
    require(argc == 6, "usage: meteor_render_parity ASSETS SCENE RAW_CACHE NATIVE_OUTPUT REPORT");
    const fs::path assets = argv[1], scenePath = argv[2], cache = argv[3],
                   output = argv[4], reportPath = argv[5];
    for (auto setting : std::vector<std::pair<const char *, const char *>>{
             {"METEOR_TH2D", "0.30"}, {"METEOR_2D_HIDE", "7"},
             {"METEOR_SEG2D_OVERLAY", "0"}, {"METEOR_DEPTH_PANEL", "1"},
             {"METEOR_DEPTH_BINS", "64"}, {"METEOR_UNK2D", "1"},
             {"METEOR_SEG_FUSE", "1"}, {"METEOR_NO_THIN", "0"},
             {"METEOR_RISK_GAIN", "1"}, {"METEOR_STAT_LOGIT_THRESH", "0"},
             {"METEOR_BEV_NMS_IOU", "0.3"}, {"METEOR_STRAIGHT_PREF", "0"}})
      setenv(setting.first, setting.second, 1);
    unsetenv("METEOR_UNK2D_TH");
    auto result = readJson(output / "native_result.json");
    require(result.at("status") == "completed" && result.at("mode") == "baseline",
            "Only a completed default baseline can be compared");
    const auto &threshold = result.at("thresholds");
    require(std::abs(threshold.at("det2d").get<double>() - .30) < 1e-6 &&
                std::abs(threshold.at("vehicle").get<double>() - .35) < 1e-6 &&
                std::abs(threshold.at("vru").get<double>() - .15) < 1e-6,
            "Reference renderer uses original default thresholds");
    Scene scene(scenePath, assets, result.at("completed_frames"), false);
    Json frames = Json::array();
    size_t checks = 0;
    for (size_t index = 0; index < scene.frames.size(); ++index) {
      const auto frame = readJson(output / "frames" / numbered(index) / "frame.json");
      auto arrays = loadNpz(cache / "predictions" / (numbered(index) + ".npz"));
      RenderViews views(arrays);
      const auto raw = scene.images(index);
      const auto &source = scene.frames[index];
      const double latency = frame.at("metrics").at("inference_ms");
      auto canvas = compose_frame(raw, cameras, scene.K.data(), scene.T.data(),
                                  source.speed, views.views, latency,
                                  latency > 0 ? 1000 / latency : 0, source.pose.data());
      const auto &frameAssets = frame.at("assets");
      auto compareEncoded = [&](const std::string &relative, const cv::Mat &reference) {
        const fs::path file = output / relative;
        std::vector<uchar> encoded;
        require(cv::imencode(file.extension().string(), reference, encoded), "Reference encoding failed");
        const std::string actual = readText(file);
        require(actual.size() == encoded.size() &&
                    std::memcmp(actual.data(), encoded.data(), encoded.size()) == 0,
                "Original render encoded-byte mismatch at frame " + std::to_string(index) + ": " + relative);
        ++checks;
      };
      for (const int camera : {1, 0, 2, 4, 3, 5}) {
        const int tile = camera == 1 ? 0 : camera == 0 ? 1 : camera == 2 ? 2 :
                         camera == 4 ? 4 : camera == 3 ? 5 : 6;
        const auto &a = frameAssets.at("cameras").at(cameras[camera]);
        compareEncoded(a.at("overlay"), canvas(cv::Rect(8 + tile % 4 * 381,
                                                       34 + tile / 4 * 236, 375, 210)));
        compareEncoded(a.at("depth"), canvas(cv::Rect(8 + tile % 4 * 381,
                                                     34 + (2 + tile / 4) * 236, 375, 210)));
      }
      auto bev = cv::imread((output / frameAssets.at("bev").get<std::string>()).string());
      require(!bev.empty(), "Missing BEV asset");
      constexpr int left = 8 + 4 * 381 + 6, width = 1920 - left - 8;
      if (bev.cols > width)
        cv::resize(bev, bev, {width, int(double(bev.rows) * width / bev.cols)});
      const int height = std::min(bev.rows, 1040);
      require(cv::norm(bev(cv::Rect(0, 0, bev.cols, height)),
                       canvas(cv::Rect(left, 34, bev.cols, height)), cv::NORM_INF) == 0,
              "Original temporal BEV pixel mismatch at frame " + std::to_string(index));
      ++checks;
      cv::Mat occ(1080, 1920, CV_8UC3, cv::Scalar(0, 0, 0));
      drawOccupancy(occ, views);
      compareEncoded(frameAssets.at("occupancy_preview"), occ(cv::Rect(8, 712, 426, 360)));
      frames.push_back({{"frame_index", index}, {"checks", 14}, {"exact", true}});
      if (index % 20 == 0 || index + 1 == scene.frames.size())
        std::cout << "RENDER_PARITY " << index + 1 << "/" << scene.frames.size() << std::endl;
    }
    writeJson(reportPath, {{"success", true}, {"frames", frames}, {"checks", checks},
                           {"reference", "unchanged original render.cpp + viz.cpp + decode.cpp"},
                           {"scope", "six camera overlay JPEG/depth PNG encoded bytes, temporal BEV pixels, OCC preview PNG encoded bytes"}});
    return 0;
  } catch (const std::exception &error) {
    std::cerr << error.what() << std::endl;
    return 1;
  }
}
