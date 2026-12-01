// EXP10 offline adapter. Each invocation owns its renderer history; thresholds
// replay the same raw tensors in source order, while occlusion changes pixels
// before the original CUDA normalization and dual-DLA inference.
#include "dla_runtime.hpp"
#include "video.hpp"
#include "viz.hpp"
#include <csignal>
#include <set>
#include <sys/file.h>

namespace mt {
using namespace md;
volatile std::sig_atomic_t stopped = 0;
void onSignal(int) { stopped = 1; }
const std::array<int, 6> visible = {1, 0, 2, 4, 3, 5};
const std::set<std::string> outputNames = {
    "lane",     "depth",   "seg2d",      "hm",        "reg",
    "hm2d_s0",  "hm2d_s1", "hm2d_s2",    "reg2d_s0",  "reg2d_s1",
    "reg2d_s2", "ego",     "occ",        "traj",      "stationary",
    "tl",       "risk",    "lane_logit", "depth_mean"};
struct Options {
  fs::path assets, scene, output, cache, reference;
  std::string mode = "baseline", mask;
  float th2d = .30f, vehicle = .35f, vru = .15f;
  int frames = 0;
  bool check = false;
};
Options options(int argc, char **argv) {
  Options o;
  for (int i = 1; i < argc; ++i) {
    std::string k = argv[i];
    if (k == "--check") {
      o.check = true;
      continue;
    }
    if (k == "--help") {
      std::cout << "meteor_teaching --assets DIR --scene DIR --output DIR "
                   "--raw-cache DIR "
                   "--mode baseline|threshold|occlusion [--mask-camera CAM_*] "
                   "[--th2d .30] "
                   "[--th-vehicle .35] [--th-vru .15] [--frames N] "
                   "[--reference DIR] [--check]\n";
      std::exit(0);
    }
    require(i + 1 < argc, "Missing value: " + k);
    std::string v = argv[++i];
    if (k == "--assets")
      o.assets = v;
    else if (k == "--scene")
      o.scene = v;
    else if (k == "--output")
      o.output = v;
    else if (k == "--raw-cache")
      o.cache = v;
    else if (k == "--reference")
      o.reference = v;
    else if (k == "--mode")
      o.mode = v;
    else if (k == "--mask-camera")
      o.mask = v;
    else if (k == "--th2d")
      o.th2d = std::stof(v);
    else if (k == "--th-vehicle")
      o.vehicle = std::stof(v);
    else if (k == "--th-vru")
      o.vru = std::stof(v);
    else if (k == "--frames") {
      o.frames = std::stoi(v);
      require(o.frames > 0, "frames must be positive");
    } else
      throw std::runtime_error("Unknown option: " + k);
  }
  require(!o.assets.empty() && !o.scene.empty() && !o.output.empty(),
          "assets, scene and output are required");
  require(o.check || !o.cache.empty(), "raw-cache is required");
  require(o.mode == "baseline" || o.mode == "threshold" ||
              o.mode == "occlusion",
          "Invalid mode");
  for (float t : {o.th2d, o.vehicle, o.vru})
    require(std::isfinite(t) && t >= 0 && t <= 1,
            "Threshold must be finite in [0,1]");
  const bool visibleMask =
      std::any_of(visible.begin(), visible.end(),
                  [&](int i) { return cameras[i] == o.mask; });
  require(o.mode == "occlusion" ? visibleMask : o.mask.empty(),
          "Occlusion requires exactly one displayed camera; other modes forbid "
          "mask-camera");
  return o;
}
Json thresholds(const Options &o) {
  return {{"det2d", o.th2d}, {"vehicle", o.vehicle}, {"vru", o.vru}};
}
std::string bytesDigest(const uint8_t *data, size_t bytes) {
  unsigned char digest[EVP_MAX_MD_SIZE];
  unsigned int size = 0;
  require(EVP_Digest(data, bytes, digest, &size, EVP_sha256(), nullptr) == 1,
          "Input digest failed");
  std::ostringstream text;
  text << std::hex << std::setfill('0');
  for (unsigned int i = 0; i < size; ++i)
    text << std::setw(2) << unsigned(digest[i]);
  return text.str();
}
void configure(const Options &o) {
  setenv("METEOR_TH2D", std::to_string(o.th2d).c_str(), 1);
  setenv("METEOR_TH_VEHICLE", std::to_string(o.vehicle).c_str(), 1);
  setenv("METEOR_TH_VRU", std::to_string(o.vru).c_str(), 1);
  // Pin established renderer defaults, so a service environment cannot change
  // a student's comparison invisibly.
  for (auto p : std::vector<std::pair<const char *, const char *>>{
           {"METEOR_2D_HIDE", "7"},
           {"METEOR_SEG2D_OVERLAY", "0"},
           {"METEOR_DEPTH_PANEL", "1"},
           {"METEOR_DEPTH_BINS", "64"},
           {"METEOR_UNK2D", "1"},
           {"METEOR_SEG_FUSE", "1"},
           {"METEOR_NO_THIN", "0"},
           {"METEOR_RISK_GAIN", "1"},
           {"METEOR_STAT_LOGIT_THRESH", "0"},
           {"METEOR_BEV_NMS_IOU", "0.3"},
           {"METEOR_STRAIGHT_PREF", "0"}})
    setenv(p.first, p.second, 1);
  unsetenv("METEOR_UNK2D_TH");
}
Json verifyAssets(const Options &o) {
  const auto m = readJson(o.assets / "assets.json");
  const std::set<std::string> required = {
      "backbone_b4_dla_int8.engine", "gpu_tail_int8.engine",
      "libmeteor_lift.so", "libdla_normalize.so", "calibration.json"};
  std::set<std::string> seen;
  Json files = Json::object();
  for (const auto &f : m.at("files")) {
    const std::string n = f.at("name");
    require(required.count(n) && seen.insert(n).second,
            "Unexpected or duplicate model asset: " + n);
    const auto hash = sha256(o.assets / n);
    require(hash == f.at("sha256"), "Asset SHA256 mismatch: " + n);
    files[n] = hash;
  }
  require(seen == required, "Model manifest must bind both engines, both "
                            "libraries and calibration.json");
  require(m.value("calibration_domain", "") == "dataset_replay",
          "Teaching requires dataset_replay calibration domain");
  require(m.at("camera_order") == Json(cameras), "Model camera order mismatch");
  return files;
}
Json tensorSpecs(const Engine &e) {
  Json j = Json::object();
  for (const auto &[n, t] : e.tensors)
    j[n] = {{"shape", t.shape},
            {"dtype", t.dtype},
            {"input", t.input},
            {"bytes", t.bytes}};
  return j;
}
void verifyEngine(Hybrid &h) {
  auto &tail = *h.tails[0];
  std::set<std::string> names, inputs;
  for (const auto &[n, t] : tail.tensors)
    (t.input ? inputs : names).insert(n);
  require(names == outputNames,
          "GPU tail must expose the exact 19 output names");
  std::set<std::string> expectedInputs = {"v0"};
  for (int i = 1; i <= 4; ++i)
    expectedInputs.insert("/net/lat" + std::to_string(i) + "/Conv_output_0");
  require(inputs == expectedInputs,
          "Unsupported GPU tail input contract (history/map/lidar inputs are "
          "not supplied)");
  require(tail.tensors.at("v0").dtype == "<f4" &&
              tail.tensors.at("v0").bytes == 4,
          "v0 must be one float32 scalar");
  const std::map<std::string, std::vector<int64_t>> fixed = {
      {"lane", {1, 800, 500}},
      {"ego", {1, 42}},
      {"tl", {1, 4}},
      {"hm", {1, 2, 400, 250}},
      {"reg", {1, 6, 400, 250}},
      {"stationary", {1, 1, 400, 250}},
      {"traj", {1, 39, 400, 250}},
      {"occ", {1, 10, 16, 200, 200}},
      {"risk", {1, 1, 400, 250}},
      {"lane_logit", {1, 9, 800, 500}}};
  for (const auto &[n, s] : fixed)
    require(tail.tensors.at(n).shape == s, "Output shape mismatch: " + n);
  for (const auto &n : {"lane", "depth", "seg2d"})
    require(tail.tensors.at(n).dtype == "|u1",
            "Expected uint8 class/bin map: " + std::string(n));
  for (const auto &n : {"depth", "seg2d"}) {
    const auto &s = tail.tensors.at(n).shape;
    require(s == std::vector<int64_t>({1, 8, 108, 192}),
            "Camera map shape mismatch: " + std::string(n));
  }
  require(tail.tensors.at("depth_mean").shape ==
              std::vector<int64_t>({1, 8, 54, 96}),
          "depth_mean shape mismatch");
  for (int i = 0; i < 3; ++i) {
    const int stride = 4 << i;
    require(tail.tensors.at("hm2d_s" + std::to_string(i)).shape ==
                std::vector<int64_t>({1, 8, 10, 432 / stride, 768 / stride}),
            "2D heatmap shape mismatch");
    require(tail.tensors.at("reg2d_s" + std::to_string(i)).shape ==
                std::vector<int64_t>({1, 8, 4, 432 / stride, 768 / stride}),
            "2D regression shape mismatch");
  }
  for (const auto &[n, t] : tail.tensors)
    if (!t.input && n != "lane" && n != "depth" && n != "seg2d")
      require(t.dtype == "<f2" || t.dtype == "<f4",
              "Expected floating output: " + n);
  for (int core = 0; core < 2; ++core) {
    const auto &b = *h.dlas[core];
    std::set<std::string> bin, bout;
    for (const auto &[n, t] : b.tensors)
      (t.input ? bin : bout).insert(n);
    require(bin == std::set<std::string>{"/net/Reshape_output_0"},
            "Unexpected DLA input names");
    auto expected = expectedInputs;
    expected.erase("v0");
    require(bout == expected, "Unexpected DLA boundary outputs");
    const auto &t = b.tensors.at("/net/Reshape_output_0");
    require(t.shape == std::vector<int64_t>({4, 3, 432, 768}) &&
                t.dtype == "<f2",
            "DLA input must be FP16 [4,3,432,768]");
    for (const auto &n : bout) {
      const auto &a = b.tensors.at(n);
      const auto &z = tail.tensors.at(n);
      auto s = a.shape;
      s[0] *= 2;
      require(s == z.shape && a.dtype == z.dtype && a.bytes * 2 == z.bytes,
              "DLA/GPU boundary mismatch: " + n);
    }
  }
}
Arrays rawArrays(const Engine &e) {
  Arrays a;
  for (const auto &[n, t] : e.tensors)
    if (!t.input) {
      Array x;
      x.dtype = t.dtype;
      x.shape = t.shape;
      const auto *p = static_cast<const uint8_t *>(t.host);
      x.data.assign(p, p + t.bytes);
      a.emplace(n, std::move(x));
    }
  return a;
}
void validateArrays(const Arrays &a, const Json &spec) {
  require(a.size() == 19, "Raw frame must contain 19 tensors");
  for (const auto &n : outputNames) {
    const auto &v = a.at(n);
    const auto &s = spec.at(n);
    require(v.shape == s.at("shape").get<std::vector<int64_t>>() &&
                v.dtype == s.at("dtype") && v.data.size() == s.at("bytes"),
            "Raw tensor layout mismatch: " + n);
    if (v.dtype == "<f2" || v.dtype == "<f4") {
      cv::Mat src(1, int(v.count()), v.dtype == "<f2" ? CV_16F : CV_32F,
                  const_cast<uint8_t *>(v.data.data()));
      cv::Mat f;
      if (v.dtype == "<f2")
        src.convertTo(f, CV_32F);
      else
        f = src;
      require(cv::checkRange(f), "Non-finite raw output: " + n);
    }
  }
}
std::vector<uint8_t> pack(const std::vector<cv::Mat> &raw) {
  std::vector<uint8_t> rgb(Hybrid::imageBytes);
  for (int c = 0; c < 8; ++c)
    for (int y = 0; y < 432; ++y)
      for (int x = 0; x < 768; ++x) {
        const auto p = raw[c].at<cv::Vec3b>(y, x);
        const size_t i = size_t(c) * 3 * 432 * 768 + y * 768 + x;
        rgb[i] = p[2];
        rgb[i + 432 * 768] = p[1];
        rgb[i + 2 * 432 * 768] = p[0];
      }
  return rgb;
}
void saveImage(const fs::path &p, const cv::Mat &im) {
  require(!im.empty(), "Cannot publish empty image: " + p.string());
  const auto tmp =
      p.parent_path() / (p.stem().string() + ".tmp" + p.extension().string());
  require(cv::imwrite(tmp.string(), im), "Image write failed");
  fs::rename(tmp, p);
}
void saveBytes(const fs::path &p, const std::vector<uint8_t> &bytes) {
  auto temp = p.string() + ".tmp";
  std::ofstream f(temp, std::ios::binary);
  f.write(reinterpret_cast<const char *>(bytes.data()), bytes.size());
  f.close();
  require(bool(f), "Binary write failed");
  fs::rename(temp, p);
}
cv::Mat transparent(const cv::Mat &bgr) {
  cv::Mat out;
  cv::cvtColor(bgr, out, cv::COLOR_BGR2BGRA);
  for (int y = 0; y < out.rows; ++y)
    for (int x = 0; x < out.cols; ++x) {
      auto &p = out.at<cv::Vec4b>(y, x);
      p[3] = (p[0] == 1 && p[1] == 1 && p[2] == 1) ? 0 : 255;
    }
  return out;
}
const cv::Vec3b segPalette[21] = {
    {0, 0, 0},       {255, 30, 0},   {142, 0, 0},    {100, 80, 0},
    {100, 60, 0},    {230, 0, 0},    {32, 11, 119},  {60, 20, 220},
    {255, 196, 196}, {30, 170, 250}, {0, 220, 220},  {128, 64, 128},
    {232, 35, 244},  {255, 0, 0},    {255, 0, 255},  {0, 0, 0},
    {156, 102, 102}, {70, 70, 70},   {35, 142, 107}, {180, 130, 70},
    {128, 196, 128}};
Json publish(const Options &o, const Scene &s, size_t index, const Arrays &a,
             const std::vector<cv::Mat> &raw, double inferMs, bool reused,
             const Json &identity, const Json &inputProof) {
  const double started = now();
  RenderViews v(a);
  MeteorRenderCapture cap;
  const auto &f = s.frames[index];
  auto canvas = compose_frame(
      raw, cameras, s.K.data(), s.T.data(), f.speed, v.views, inferMs,
      inferMs > 0 ? 1000 / inferMs : 0, f.pose.data(), nullptr, &cap);
  const auto rel = fs::path("frames") / numbered(index);
  const auto dir = o.output / rel;
  fs::create_directories(dir);
  auto asset = [&](const std::string &name, const cv::Mat &im) {
    saveImage(dir / name, im);
    return (rel / name).generic_string();
  };
  Json cams = Json::object(), cameraData = Json::object();
  for (int c : visible) {
    const auto &name = cameras[c];
    Json p;
    p["rgb"] = asset(name + "_rgb.jpg", raw[c]);
    const int tile = c == 1   ? 0
                     : c == 0 ? 1
                     : c == 2 ? 2
                     : c == 4 ? 4
                     : c == 3 ? 5
                              : 6;
    p["overlay"] = asset(name + "_overlay.jpg",
                         canvas(cv::Rect(8 + (tile % 4) * 381,
                                         34 + (tile / 4) * 236, 375, 210)));
    p["depth"] = asset(name + "_depth.png",
                       canvas(cv::Rect(8 + (tile % 4) * 381,
                                       34 + (2 + tile / 4) * 236, 375, 210)));
    const auto &seg = a.at("seg2d");
    cv::Mat sm(108, 192, CV_8UC3);
    for (int y = 0; y < 108; ++y)
      for (int x = 0; x < 192; ++x) {
        const int k = seg.data[(c * 108 + y) * 192 + x];
        sm.at<cv::Vec3b>(y, x) = k < 21 ? segPalette[k] : cv::Vec3b(0, 0, 0);
      }
    p["segmentation"] = asset(name + "_seg.png", sm);
    cv::Mat b2(432, 768, CV_8UC3, cv::Scalar(1, 1, 1)), b3 = b2.clone();
    std::vector<Box2D> shown;
    Json boxes = Json::array();
    for (const auto &b : cap.boxes2d[c]) {
      boxes.push_back({{"class_id", b.cls},
                       {"score", b.sc},
                       {"cx", b.cx},
                       {"cy", b.cy},
                       {"width", b.w},
                       {"height", b.h},
                       {"default_visible", b.cls != 7}});
      if (b.cls != 7)
        shown.push_back(b);
    }
    draw_boxes2d(b2, shown, 768, 432);
    draw_boxes_on_rgb(b3, cap.boxes3d, s.K.data() + c * 9, s.T.data() + c * 16,
                      768, 432);
    p["overlay_2d"] = asset(name + "_2d.png", transparent(b2));
    p["overlay_3d"] = asset(name + "_3d.png", transparent(b3));
    cv::Mat path(432, 768, CV_8UC4, cv::Scalar(0, 0, 0, 0));
    if (c == 0 && !cap.path_layer.empty())
      cv::resize(cap.path_layer, path, path.size(), 0, 0, cv::INTER_LINEAR);
    p["overlay_path"] = asset(name + "_path.png", path);
    const auto &depthMean = v.floats.at("depth_mean");
    constexpr size_t depthPixels = 54 * 96;
    const float *depthValues = depthMean.data() + size_t(c) * depthPixels;
    std::vector<uint8_t> depthBytes(depthPixels * sizeof(float));
    std::memcpy(depthBytes.data(), depthValues, depthBytes.size());
    saveBytes(dir / (name + "_depth_mean.bin"), depthBytes);
    p["depth_mean_binary"] =
        (rel / (name + "_depth_mean.bin")).generic_string();
    double depthSum = 0;
    for (size_t i = 0; i < depthPixels; ++i)
      depthSum += depthValues[i];
    cams[name] = p;
    cameraData[name] = {
        {"width", 768},
        {"height", 432},
        {"boxes2d", boxes},
        {"depth_mean",
         {{"width", 96},
          {"height", 54},
          {"format", "float32_le"},
          {"unit", "m"},
          {"min", *std::min_element(depthValues, depthValues + depthPixels)},
          {"max", *std::max_element(depthValues, depthValues + depthPixels)},
          {"mean", depthSum / depthPixels}}}};
  }
  Json assets = {{"cameras", cams},
                 {"bev", asset("bev.png", cap.bev_composite)},
                 {"bev_semantic", asset("bev_semantic.png", cap.bev_semantic)},
                 {"bev_full_semantic",
                  asset("bev_full_semantic.png", cap.bev_full_semantic)},
                 {"bev_risk", asset("bev_risk.png", cap.bev_risk)}};
  cv::Mat occCanvas(1080, 1920, CV_8UC3, cv::Scalar(0, 0, 0));
  drawOccupancy(occCanvas, v);
  assets["occupancy_preview"] =
      asset("occupancy.png", occCanvas(cv::Rect(8, 712, 426, 360)));
  std::vector<uint8_t> vox;
  vox.reserve(640000);
  const auto &occ = v.floats.at("occ");
  constexpr size_t stride = 16 * 200 * 200;
  for (int z = 0; z < 16; ++z)
    for (int r = 0; r < 200; ++r)
      for (int c = 0; c < 200; ++c) {
        const size_t i = (z * 200 + r) * 200 + c;
        int best = 0;
        for (int k = 1; k < 10; ++k)
          if (occ[k * stride + i] > occ[best * stride + i])
            best = k;
        if (best)
          vox.insert(vox.end(),
                     {uint8_t(r), uint8_t(c), uint8_t(z), uint8_t(best)});
      }
  saveBytes(dir / "occupancy.bin", vox);
  assets["occupancy_binary"] = (rel / "occupancy.bin").generic_string();
  Json objects = Json::array();
  const auto &traj = v.floats.at("traj");
  const auto &stat = v.floats.at("stationary");
  for (const auto &b : cap.boxes3d) {
    // Match the original BEV renderer's double arithmetic at cell boundaries.
    const int r = int((80.0 - b.x) / .4), c = int((50.0 - b.y) / .4);
    Json future = Json::array(), futurePaths = Json::array(),
         futureProb = Json::array();
    int selectedMode = 0;
    bool stationary = false;
    if (r >= 0 && r < 400 && c >= 0 && c < 250) {
      const size_t i = r * 250 + c;
      int k = 0;
      for (int j = 1; j < 3; ++j)
        if (traj[(36 + j) * 100000 + i] > traj[(36 + k) * 100000 + i])
          k = j;
      selectedMode = k;
      std::array<double, 3> probs{};
      double total = 0;
      for (int q = 0; q < 3; ++q) {
        total += (probs[q] = std::exp(double(traj[(36 + q) * 100000 + i] -
                                             traj[(36 + k) * 100000 + i])));
        Json points = Json::array();
        for (int j = 0; j < 6; ++j)
          points.push_back({b.x + traj[(q * 12 + j * 2) * 100000 + i],
                            b.y + traj[(q * 12 + j * 2 + 1) * 100000 + i]});
        futurePaths.push_back(points);
      }
      for (double p : probs)
        futureProb.push_back(p / total);
      for (int j = 0; j < 6; ++j)
        future.push_back({b.x + traj[(k * 12 + j * 2) * 100000 + i],
                          b.y + traj[(k * 12 + j * 2 + 1) * 100000 + i]});
      stationary = cap.stationary_head_healthy
                       ? stat[i] > 0
                       : std::hypot(traj[(k * 12 + 10) * 100000 + i],
                                    traj[(k * 12 + 11) * 100000 + i]) < .5;
    }
    objects.push_back({{"class_id", b.cls},
                       {"score", b.sc},
                       {"x", b.x},
                       {"y", b.y},
                       {"length", b.l},
                       {"width", b.w},
                       {"yaw", b.yaw},
                       {"stationary", stationary},
                       {"stationary_source", cap.stationary_head_healthy
                                                 ? "stationary_logit"
                                                 : "trajectory_fallback"},
                       {"future_paths", futurePaths},
                       {"selected_mode", selectedMode},
                       {"probabilities", futureProb},
                       {"future_xy", future}});
  }
  const auto &e = v.floats.at("ego");
  Json paths = Json::array();
  for (int k = 0; k < 3; ++k) {
    Json p = Json::array();
    for (int j = 0; j < 6; ++j)
      p.push_back({e[k * 12 + j * 2], e[k * 12 + j * 2 + 1]});
    paths.push_back(p);
  }
  const auto &tl = v.floats.at("tl");
  float mx = *std::max_element(tl.begin(), tl.end());
  std::vector<double> prob(4);
  double sum = 0;
  for (int i = 0; i < 4; ++i)
    sum += (prob[i] = std::exp(double(tl[i] - mx)));
  for (auto &p : prob)
    p /= sum;
  const int t = int(std::max_element(prob.begin(), prob.end()) - prob.begin());
  const std::array<const char *, 4> states = {"none", "green", "yellow", "red"};
  Json result = {
      {"schema_version", 1},
      {"frame_index", index},
      {"index", index},
      {"frame_id", std::to_string(f.index)},
      {"source_frame_id", f.index},
      {"mode", o.mode},
      {"masked_camera", o.mask.empty() ? Json(nullptr) : Json(o.mask)},
      {"speed_mps", f.speed},
      {"thresholds", thresholds(o)},
      {"identity", identity},
      {"input_proof", inputProof},
      {"cameras", cameraData},
      {"assets", assets},
      {"objects", objects},
      {"ego",
       {{"paths", paths},
        {"probabilities", cap.mode_probabilities},
        {"selected_mode", cap.selected_mode},
        {"steer_rad", e[39]},
        {"accel_mps2", e[40]},
        {"brake_probability", 1 / (1 + std::exp(-double(e[41])))}}},
      {"traffic_light",
       {{"available", true},
        {"probabilities", prob},
        {"state", states[t]},
        {"confidence", prob[t]}}},
      {"occupancy",
       {{"format", "row_col_z_class_u8"},
        {"record_bytes", 4},
        {"grid_shape", {200, 200, 16}},
        {"resolution_m", .4},
        {"origin_m", {40, 40, -1}},
        {"axis_sign", {-1, -1, 1}},
        {"voxel_count", vox.size() / 4}}},
      {"bev",
       {{"x_range_m", {-60, 60}},
        {"y_range_m", {-25, 25}},
        {"pixel_size", {cap.bev_semantic.cols, cap.bev_semantic.rows}},
        {"full_x_range_m", {-80, 80}},
        {"full_y_range_m", {-50, 50}},
        {"full_pixel_size", {500, 800}}}},
      {"metrics",
       {{"inference_ms", inferMs},
        {"render_ms", (now() - started) * 1000},
        {"raw_reused", reused}}}};
  writeJson(dir / "frame.json", result);
  return result;
}
Json compare(const Arrays &a, const fs::path &path) {
  const auto b = loadNpz(path);
  require(b.size() == a.size(), "Reference tensor count mismatch");
  Json mismatches = Json::array();
  for (const auto &[n, v] : a) {
    const auto &q = b.at(n);
    if (v.shape != q.shape || v.dtype != q.dtype || v.data != q.data)
      mismatches.push_back(n);
  }
  return {{"tensors_compared", a.size()},
          {"bit_exact", mismatches.empty()},
          {"mismatched_tensors", mismatches}};
}
int run(const Options &o) {
  fs::create_directories(o.output);
  configure(o);
  const double started = now();
  auto update = [&](Json j) {
    j["mode"] = o.mode;
    j["elapsed_s"] = now() - started;
    writeJson(o.output / "live.json", j);
  };
  update(
      {{"status", "checking"}, {"completed_frames", 0}, {"total_frames", 0}});
  const auto hashes = verifyAssets(o);
  Scene scene(o.scene, o.assets, o.frames, false);
  Json identity = {
      {"assets", hashes},
      {"scene_manifest_sha256", sha256(o.scene / "manifest.json")},
      {"ego_motion_sha256", sha256(o.scene / "ego_motion.npz")},
      {"camera_order", cameras},
      {"masked_camera", o.mask.empty() ? Json(nullptr) : Json(o.mask)}};
  // Engine validation is performed even for cached threshold replay: an upload
  // cannot silently substitute a shape-compatible file without import checks.
  auto hybrid = std::make_unique<Hybrid>(o.assets);
  verifyEngine(*hybrid);
  const auto specs = tensorSpecs(*hybrid->tails[0]);
  Json inspection = {{"schema_version", 1},
                     {"identity", identity},
                     {"tail_tensors", specs},
                     {"backbone_tensors", tensorSpecs(*hybrid->dlas[0])},
                     {"dla_cores", {0, 1}},
                     {"all_19_outputs", true}};
  writeJson(o.output / "model_inspection.json", inspection);
  const Json contract = {{"backbone", inspection.at("backbone_tensors")},
                         {"tail", specs}};
  if (o.check && o.frames == 0) {
    Json final = {{"status", "completed"},
                  {"success", true},
                  {"check_only", true},
                  {"completed_frames", 0},
                  {"total_frames", scene.frames.size()},
                  {"all_19_outputs", true},
                  {"identity", identity},
                  {"inspection", inspection},
                  {"tensor_contract", contract}};
    writeJson(o.output / "native_result.json", final);
    update(final);
    std::cout << "COMPLETE " << final.dump() << std::endl;
    return 0;
  }
  fs::path cache = o.cache.empty() ? o.output / "smoke_cache" : o.cache;
  fs::create_directories(cache / "predictions");
  Json cacheManifest = {{"schema_version", 1},
                        {"identity", identity},
                        {"output_specs", specs},
                        {"completed_frames", 0},
                        {"frames", Json::array()}};
  if (fs::exists(cache / "raw_manifest.json")) {
    cacheManifest = readJson(cache / "raw_manifest.json");
    require(
        cacheManifest.at("identity") == identity,
        "Raw cache identity differs from model, scene or occlusion variant");
    require(cacheManifest.at("output_specs") == specs,
            "Raw cache tensor contract mismatch");
  }
  Json all = Json::array();
  size_t completed = 0, reusedCount = 0, comparedCount = 0;
  double inferTotal = 0;
  const size_t count = scene.frames.size();
  for (size_t i = 0; i < count && !stopped; ++i) {
    Json imageHashes = Json::object();
    for (const auto &c : cameras)
      imageHashes[c] = sha256(o.scene / scene.manifest.at("frames")
                                            .at(i)
                                            .at("imgs")
                                            .at(c)
                                            .get<std::string>());
    auto raw = scene.images(i);
    auto rgb = pack(raw);
    constexpr size_t cameraBytes = 3 * 432 * 768;
    Json inputProof = {{"masked_camera_applied", !o.mask.empty()},
                       {"camera_rgb_chw_sha256", Json::object()}};
    for (size_t c = 0; c < cameras.size(); ++c) {
      auto *pixels = rgb.data() + c * cameraBytes;
      const auto before = bytesDigest(pixels, cameraBytes);
      if (cameras[c] == o.mask) {
        raw[c].setTo(cv::Scalar(0, 0, 0));
        std::fill(pixels, pixels + cameraBytes, uint8_t(0));
      }
      inputProof["camera_rgb_chw_sha256"][cameras[c]] = {
          {"before", before}, {"after", bytesDigest(pixels, cameraBytes)}};
    }
    inputProof["masked_camera"] = o.mask.empty() ? Json(nullptr) : Json(o.mask);
    const auto file = cache / "predictions" / (numbered(i) + ".npz");
    const bool reused = o.mode == "threshold" && fs::is_regular_file(file) &&
                        i < cacheManifest.at("completed_frames").get<size_t>();
    Arrays arrays;
    double inferMs = 0;
    if (reused) {
      const auto &entry = cacheManifest.at("frames").at(i);
      require(entry.at("input_images") == imageHashes,
              "Cached frame image hashes differ from current input");
      require(entry.at("sha256") == sha256(file),
              "Raw cache file digest mismatch");
      arrays = loadNpz(file);
      ++reusedCount;
    } else {
      const double t = now();
      hybrid->prepare(rgb.data(), scene.frames[i].speed, 0);
      hybrid->launch(0);
      hybrid->finish(0);
      inferMs = (now() - t) * 1000;
      inferTotal += inferMs;
      arrays = rawArrays(*hybrid->tails[0]);
    }
    validateArrays(arrays, specs);
    Json regression = nullptr;
    if (!o.reference.empty()) {
      regression =
          compare(arrays, o.reference / "predictions" / (numbered(i) + ".npz"));
      comparedCount += 19;
      if (!regression.at("bit_exact").get<bool>()) {
        writeJson(o.output / "regression_failure.json",
                  {{"frame_index", i}, {"comparison", regression}});
        throw std::runtime_error("Raw numerical regression mismatch");
      }
    }
    if (!reused) {
      const auto temp = cache / "predictions" / (numbered(i) + ".tmp.npz");
      saveNpz(temp, arrays);
      fs::rename(temp, file);
      auto &cached = cacheManifest["frames"];
      while (cached.size() <= i)
        cached.push_back(nullptr);
      cached[i] = {{"frame_index", i},
                   {"source_frame_id", scene.frames[i].index},
                   {"sha256", sha256(file)},
                   {"input_images", imageHashes}};
      cacheManifest["completed_frames"] = i + 1;
      writeJson(cache / "raw_manifest.json", cacheManifest);
    }
    auto frame = publish(o, scene, i, arrays, raw, inferMs, reused, identity,
                         inputProof);
    all.push_back(
        {{"frame_index", i},
         {"source_frame_id", scene.frames[i].index},
         {"frame_json",
          (fs::path("frames") / numbered(i) / "frame.json").generic_string()},
         {"inference_ms", inferMs},
         {"raw_reused", reused},
         {"regression", regression}});
    completed = i + 1;
    Json status = {{"status", "running"},
                   {"completed_frames", completed},
                   {"total_frames", count},
                   {"latest_frame", i},
                   {"frame_json", all.back().at("frame_json")}};
    update(status);
    std::cout << "FRAME " << status.dump() << std::endl;
  }
  const bool cancelled = stopped && completed < count;
  const double elapsed = now() - started;
  Json final = {
      {"schema_version", 1},
      {"status", cancelled ? "cancelled" : "completed"},
      {"success", !cancelled},
      {"mode", o.mode},
      {"masked_camera_applied", !o.mask.empty() && completed > 0},
      {"completed_frames", completed},
      {"total_frames", count},
      {"frames", all},
      {"identity", identity},
      {"thresholds", thresholds(o)},
      {"all_19_outputs", true},
      {"output_specs", specs},
      {"tensor_contract", contract},
      {"raw_reused_frames", reusedCount},
      {"raw_inferred_frames", completed - reusedCount},
      {"inference_total_ms", inferTotal},
      {"inference_fps",
       inferTotal > 0 ? (completed - reusedCount) * 1000 / inferTotal : 0},
      {"elapsed_s", elapsed},
      {"reference_tensors_compared", comparedCount},
      {"reference_bit_exact", o.reference.empty() ? Json(nullptr) : Json(true)},
      {"timing_scope", "inference_ms includes RGB copy/H2D, original "
                       "normalization, DLA0+DLA1, GPU tail and all19 D2H; "
                       "excludes JPEG decode, render, raw save and startup"}};
  writeJson(o.output / "native_result.json", final);
  update(final);
  std::cout << "COMPLETE " << final.dump() << std::endl;
  return cancelled ? 130 : 0;
}
} // namespace mt
int main(int argc, char **argv) {
  std::signal(SIGINT, mt::onSignal);
  std::signal(SIGTERM, mt::onSignal);
  std::signal(SIGPIPE, SIG_IGN);
  cv::setNumThreads(1);
  mt::Options options;
  try {
    options = mt::options(argc, argv);
    return mt::run(options);
  } catch (const std::exception &e) {
    std::cerr << "ERROR " << e.what() << std::endl;
    if (!options.output.empty())
      try {
        md::fs::create_directories(options.output);
        md::Json j = md::Json::object();
        if (md::fs::exists(options.output / "live.json"))
          j = md::readJson(options.output / "live.json");
        j["status"] = "failed";
        j["success"] = false;
        j["error"] = e.what();
        md::writeJson(options.output / "native_result.json", j);
        md::writeJson(options.output / "live.json", j);
      } catch (...) {
      }
    return 1;
  }
}
