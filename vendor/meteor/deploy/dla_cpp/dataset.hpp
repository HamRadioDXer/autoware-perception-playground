#pragma once
#include "array_io.hpp"
#include <opencv2/opencv.hpp>

namespace md {
inline const std::vector<std::string> cameras = {
    "CAM_FRONT_WIDE", "CAM_FRONT_LEFT", "CAM_FRONT_RIGHT",  "CAM_BACK_WIDE",
    "CAM_BACK_LEFT",  "CAM_BACK_RIGHT", "CAM_FRONT_NARROW", "CAM_BACK_NARROW"};
struct Frame {
  std::vector<uint8_t> rgb;
  float speed = 0;
  std::array<float, 3> pose{};
  int index = 0;
};
struct Scene {
  fs::path path;
  Json manifest;
  std::vector<Frame> frames;
  std::vector<float> K, T;
  Scene(const fs::path &p, const fs::path &assets, int limit, bool loadImages)
      : path(p), manifest(readJson(p / "manifest.json")) {
    auto geometry = readJson(assets / "calibration.json");
    require(manifest.at("cams") == geometry.at("cams"),
            "Camera calibration differs from the engine's baked lift tables; "
            "rebuild the geometry before using this scene");
    auto motion = loadNpz(p / "ego_motion.npz");
    const auto &speeds = motion.at("v0");
    const auto &poses = motion.at("pose");
    require(poses.shape.size() == 2 && poses.shape[1] == 3,
            "Invalid ego pose shape");
    K.resize(8 * 9);
    T.resize(8 * 16);
    for (int i = 0; i < 8; ++i) {
      auto &c = manifest.at("cams").at(cameras[i]);
      cv::Matx44d te;
      for (int r = 0; r < 3; ++r)
        for (int col = 0; col < 3; ++col)
          K[i * 9 + r * 3 + col] = c.at("K")[r][col].get<float>();
      for (int r = 0; r < 4; ++r)
        for (int col = 0; col < 4; ++col)
          te(r, col) = c.at("T_ego_cam")[r][col].get<double>();
      auto tc = te.inv();
      for (int j = 0; j < 16; ++j)
        T[i * 16 + j] = float(tc.val[j]);
    }
    int n = int(manifest.at("frames").size());
    if (limit > 0)
      n = std::min(n, limit);
    require(n > 0, "Empty scene");
    frames.reserve(n);
    for (int f = 0; f < n; ++f) {
      Frame frame;
      frame.index = manifest.at("frames")[f].at("frame").get<int>();
      require(frame.index >= 0, "Invalid frame index");
      frame.speed = speeds.value(frame.index);
      for (int j = 0; j < 3; ++j)
        frame.pose[j] = poses.value(frame.index * 3 + j);
      if (loadImages) {
        frame.rgb.resize(size_t(8) * 3 * 432 * 768);
        auto raw = images(f);
        for (int c = 0; c < 8; ++c) {
          auto *dst = frame.rgb.data() + size_t(c) * 3 * 432 * 768;
          for (int y = 0; y < 432; ++y) {
            const auto *row = raw[c].ptr<cv::Vec3b>(y);
            for (int x = 0; x < 768; ++x) {
              size_t i = size_t(y) * 768 + x;
              dst[i] = row[x][2];
              dst[432 * 768 + i] = row[x][1];
              dst[2 * 432 * 768 + i] = row[x][0];
            }
          }
        }
      }
      frames.push_back(std::move(frame));
    }
  }
  std::vector<cv::Mat> images(size_t index) const {
    std::vector<cv::Mat> out;
    for (auto &cam : cameras) {
      auto file =
          path /
          manifest.at("frames").at(index).at("imgs").at(cam).get<std::string>();
      cv::Mat im = cv::imread(file.string(),
                              cv::IMREAD_COLOR | cv::IMREAD_IGNORE_ORIENTATION);
      require(!im.empty() && im.cols == 768 && im.rows == 432,
              "Expected 768x432 image: " + file.string());
      out.push_back(im);
    }
    return out;
  }
};
} // namespace md
