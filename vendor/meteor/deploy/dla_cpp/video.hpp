#pragma once
#include "dataset.hpp"
#include "render.hpp"
#include <csignal>
#include <opencv2/freetype.hpp>

namespace md {
// Legacy drawing/decoding expects float32. Convert explicitly after inference;
// persisted arrays and parity checks always keep their original FP16/UINT8
// bytes.
struct RenderViews {
  std::map<std::string, std::vector<float>> floats;
  OutMap views;
  explicit RenderViews(const Arrays &arrays) {
    for (auto &[n, a] : arrays) {
      if (a.dtype == "|u1")
        views[n] = {a.data.data(), nvinfer1::DataType::kUINT8, a.shape};
      else {
        auto &dst = floats[n];
        dst.resize(a.count());
        // OpenCV's native conversion uses ARM FP16 instructions where
        // available.
        if (a.dtype == "<f2") {
          cv::Mat src(1, int(dst.size()), CV_16F,
                      const_cast<uint8_t *>(a.data.data()));
          cv::Mat target(1, int(dst.size()), CV_32F, dst.data());
          src.convertTo(target, CV_32F);
        } else
          for (size_t i = 0; i < dst.size(); ++i)
            dst[i] = a.value(i);
        views[n] = {dst.data(), nvinfer1::DataType::kFLOAT, a.shape};
      }
    }
  }
};
class Encoder {
  pid_t child = -1;
  int input = -1;

public:
  explicit Encoder(const fs::path &video) {
    std::vector<std::string> args = {
        "ffmpeg",   "-hide_banner", "-loglevel", "error",      "-nostdin",
        "-n",       "-f",           "rawvideo",  "-pix_fmt",   "bgr24",
        "-s",       "1920x1080",    "-r",        "10",         "-i",
        "pipe:0",   "-an",          "-c:v",      "libx264",    "-preset",
        "veryfast", "-crf",         "20",        "-threads",   "4",
        "-pix_fmt", "yuv420p",      "-movflags", "+faststart", video.string()};
    std::vector<char *> av;
    for (auto &s : args)
      av.push_back(s.data());
    av.push_back(nullptr);
    int pp[2];
    require(pipe2(pp, O_CLOEXEC) == 0, "Encoder pipe failed");
    child = fork();
    require(child >= 0, "Encoder fork failed");
    if (!child) {
      dup2(pp[0], STDIN_FILENO);
      close(pp[0]);
      close(pp[1]);
      execvp(av[0], av.data());
      _exit(127);
    }
    close(pp[0]);
    input = pp[1];
  }
  ~Encoder() {
    if (input >= 0)
      close(input);
    if (child > 0) {
      kill(child, SIGTERM);
      int st;
      while (waitpid(child, &st, 0) < 0 && errno == EINTR) {
      }
    }
  }
  void frame(const cv::Mat &im) {
    require(im.isContinuous() && im.rows == 1080 && im.cols == 1920 &&
                im.type() == CV_8UC3,
            "Invalid video frame");
    size_t total = im.total() * 3, sent = 0;
    while (sent < total) {
      ssize_t n = write(input, im.data + sent, total - sent);
      if (n < 0 && errno == EINTR)
        continue;
      require(n > 0, "Video encoder write failed");
      sent += n;
    }
  }
  void finish() {
    close(input);
    input = -1;
    int st = 0;
    while (waitpid(child, &st, 0) < 0 && errno == EINTR) {
    }
    child = -1;
    require(WIFEXITED(st) && WEXITSTATUS(st) == 0, "FFmpeg encoding failed");
  }
};
inline void drawOccupancy(cv::Mat &canvas, const RenderViews &data) {
  auto it = data.floats.find("occ");
  if (it == data.floats.end())
    return;
  const auto &values = it->second;
  const auto &shape = data.views.at("occ").shape;
  require(shape == std::vector<int64_t>({1, 10, 16, 200, 200}),
          "Unexpected occupancy shape");
  // Same metric crop, class palette and painter order as the original OCC view.
  constexpr int side = 200, levels = 16, crop = 120, drawLevels = 10;
  constexpr size_t stride = levels * side * side;
  cv::Mat panel(360, 426, CV_8UC3, cv::Scalar(0, 0, 0));
  const cv::Scalar colors[10] = {
      {0, 0, 0},     {244, 244, 244}, {255, 0, 0},    {32, 11, 119},
      {60, 20, 220}, {128, 64, 128},  {232, 35, 244}, {35, 142, 107},
      {70, 70, 70},  {0, 220, 220}};
  const double su = 426.0 / 180, a = su * .75, b = su * 1.15 * .375,
               sz = su * .9;
  auto pt = [&](int r, int c, int z) {
    return cv::Point(int((c - r) * a + 213),
                     int((c + r) * b - z * sz + 360 * .14));
  };
  for (int g = 0; g <= crop; g += 10) {
    cv::line(panel, pt(g, 0, 0), pt(g, crop, 0), {60, 60, 60}, 1, cv::LINE_AA);
    cv::line(panel, pt(0, g, 0), pt(crop, g, 0), {60, 60, 60}, 1, cv::LINE_AA);
  }
  std::vector<uint8_t> cls(drawLevels * crop * crop);
  for (int z = 0; z < drawLevels; ++z)
    for (int r = 0; r < crop; ++r)
      for (int c = 0; c < crop; ++c) {
        size_t i = (size_t(z) * side + r + 40) * side + c + 40;
        int best = 0;
        float score = values[i];
        for (int k = 1; k < 10; ++k)
          if (values[k * stride + i] > score) {
            best = k;
            score = values[k * stride + i];
          }
        cls[(z * crop + r) * crop + c] = best;
      }
  auto polygon = [&](std::initializer_list<cv::Point> points, cv::Scalar color,
                     bool outline = false) {
    std::vector<cv::Point> p(points);
    cv::fillConvexPoly(panel, p, color);
    if (outline)
      cv::polylines(panel, p, true, color * .45, 1);
  };
  for (int diagonal = 0; diagonal < 2 * crop - 1; ++diagonal)
    for (int r = 0; r < crop; ++r) {
      int c = diagonal - r;
      if (c < 0 || c >= crop)
        continue;
      for (int z = 0; z < drawLevels; ++z) {
        int k = cls[(z * crop + r) * crop + c];
        if (k == 5 || k == 6)
          polygon({pt(r, c, 0), pt(r + 1, c, 0), pt(r + 1, c + 1, 0),
                   pt(r, c + 1, 0)},
                  colors[k] * .55);
      }
    }
  for (int diagonal = 0; diagonal < 2 * crop - 1; ++diagonal)
    for (int z = 0; z < drawLevels; ++z)
      for (int r = 0; r < crop; ++r) {
        int c = diagonal - r;
        if (c < 0 || c >= crop)
          continue;
        int k = cls[(z * crop + r) * crop + c];
        if (k == 0 || k == 5 || k == 6 || k == 8)
          continue;
        auto color = colors[k] * (.6 + .4 * z / (drawLevels - 1));
        polygon({pt(r + 1, c, z + 1), pt(r + 1, c + 1, z + 1),
                 pt(r + 1, c + 1, z), pt(r + 1, c, z)},
                color * .55);
        polygon({pt(r, c + 1, z + 1), pt(r + 1, c + 1, z + 1),
                 pt(r + 1, c + 1, z), pt(r, c + 1, z)},
                color * .75);
        polygon({pt(r, c, z + 1), pt(r + 1, c, z + 1), pt(r + 1, c + 1, z + 1),
                 pt(r, c + 1, z + 1)},
                color, true);
      }
  cv::drawMarker(panel, pt(60, 60, 0), {0, 255, 0}, cv::MARKER_TRIANGLE_UP, 16,
                 2);
  panel.copyTo(canvas(cv::Rect(8, 712, 426, 360)));
  cv::putText(canvas, "pred OCC voxel grid +-24m (bldg hidden)", {8, 706},
              cv::FONT_HERSHEY_SIMPLEX, .5, {220, 220, 220}, 1, cv::LINE_AA);
}
inline Json renderVideo(const Scene &scene, const fs::path &run,
                        const fs::path &font) {
  auto result = readJson(run / "result.json");
  auto timing = readJson(run / "timing.json");
  auto videoDir = run / "video";
  fs::create_directories(videoDir);
  auto video =
      videoDir / ("智能网联团队_CPP_DLA_INT8_" +
                  result.at("power_mode_label").get<std::string>() + "_" +
                  std::to_string(scene.frames.size()) + "帧.mp4");
  require(!fs::exists(video), "Video already exists: " + video.string());
  auto text = cv::freetype::createFreeType2();
  text->loadFontData(font.string(), 2);
  const double fps = result.at("pipeline_throughput_fps");
  Encoder encoder(video);
  double start = now();
  for (size_t i = 0; i < scene.frames.size(); ++i) {
    auto arrays = loadNpz(run / "predictions" / (numbered(i) + ".npz"));
    RenderViews views(arrays);
    auto raw = scene.images(i);
    auto &frame = scene.frames[i];
    double latency = timing.at(i).at("latency_ms");
    auto canvas =
        compose_frame(raw, cameras, scene.K.data(), scene.T.data(), frame.speed,
                      views.views, latency, fps, frame.pose.data());
    drawOccupancy(canvas, views);
    cv::rectangle(canvas, {0, 0}, {1919, 28}, {18, 17, 16}, cv::FILLED);
    text->putText(canvas, "智能网联团队", {8, 22}, 22, {240, 240, 240}, -1,
                  cv::LINE_AA, true);
    std::ostringstream title;
    title << "/ C++ / Orin / "
          << result.at("power_mode_label").get<std::string>()
          << " / INT8 / DLA0+DLA1 + GPU / pipeline " << std::fixed
          << std::setprecision(2) << fps << " FPS / latency "
          << std::setprecision(1) << latency << " ms";
    cv::putText(canvas, title.str(), {155, 22}, cv::FONT_HERSHEY_SIMPLEX, .62,
                {240, 240, 240}, 2, cv::LINE_AA);
    const char *topCameras[] = {"CAM_FRONT_LEFT", "CAM_FRONT_WIDE",
                                "CAM_FRONT_RIGHT", "CAM_FRONT_NARROW"};
    for (int c = 0; c < 4; ++c) {
      int x = 8 + c * 381;
      cv::rectangle(canvas, {x, 34}, {x + 374, 55}, {18, 17, 16}, cv::FILLED);
      cv::putText(canvas, topCameras[c], {x + 6, 50}, cv::FONT_HERSHEY_SIMPLEX,
                  .48, {240, 240, 240}, 1, cv::LINE_AA);
    }
    std::ostringstream footer;
    footer << "Frame " << i + 1 << "/" << scene.frames.size()
           << " / C++ saved predictions / playback 10 FPS";
    cv::putText(canvas, footer.str(), {455, 1010}, cv::FONT_HERSHEY_SIMPLEX,
                .65, {240, 240, 240}, 2, cv::LINE_AA);
    encoder.frame(canvas);
    if (i == 0 || i == scene.frames.size() / 2 || i + 1 == scene.frames.size())
      require(
          cv::imwrite((videoDir / ("frame_" + numbered(i) + ".jpg")).string(),
                      canvas),
          "Preview write failed");
    if (i % 20 == 0 || i + 1 == scene.frames.size())
      std::cout << "RENDER " << i + 1 << "/" << scene.frames.size()
                << std::endl;
  }
  encoder.finish();
  auto probe = Json::parse(runRead(
      {"ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
       "-show_entries",
       "stream=codec_name,width,height,nb_read_frames,avg_frame_rate,duration",
       "-of", "json", video.string()}));
  auto stream = probe.at("streams").at(0);
  require(stream.at("codec_name") == "h264" && stream.at("width") == 1920 &&
              stream.at("height") == 1080,
          "Video format verification failed");
  require(std::stoul(stream.at("nb_read_frames").get<std::string>()) ==
              scene.frames.size(),
          "Video frame count mismatch");
  Json out = {{"success", true},
              {"video", video.string()},
              {"frames", scene.frames.size()},
              {"playback_fps", 10},
              {"pipeline_fps", fps},
              {"render_and_encode_elapsed_s", now() - start},
              {"sha256", sha256(video)},
              {"ffprobe", probe},
              {"runtime", "C++ OpenCV + native FFmpeg; no Python"},
              {"note", "Offline rendering after inference; playback rate is "
                       "not inference throughput"}};
  writeJson(videoDir / "verification.json", out);
  std::cout << "VIDEO " << video << std::endl;
  return out;
}
} // namespace md
