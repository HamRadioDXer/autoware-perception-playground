// C++ producer for the SAME rings used by libmeteor_tap.so.
// --step waits for publication for deterministic parity validation.
#include "dataset.hpp"
#include "live_input.hpp"
#include <csignal>
#include <thread>

namespace {
volatile std::sig_atomic_t stopped = 0;
void onSignal(int) { stopped = 1; }
}
int main(int argc, char **argv) {
  using namespace md;
  try {
    std::signal(SIGINT, onSignal); std::signal(SIGTERM, onSignal);
    fs::path scenePath, assets, rigPath;
    std::string vehicleName = "/meteor_dla_replay_vehicle";
    std::string resultName = "/meteor_dla_replay_result", drop;
    double fps = 30;
    int frames = 0;
    bool step = false, loop = false;
    for (int i = 1; i < argc; ++i) {
      const std::string a = argv[i];
      if (a == "--step") { step = true; continue; }
      if (a == "--loop") { loop = true; continue; }
      require(i+1 < argc, "Missing value: " + a);
      const std::string v = argv[++i];
      if (a == "--scene") scenePath = v;
      else if (a == "--assets") assets = v;
      else if (a == "--rig") rigPath = v;
      else if (a == "--vehicle-shm") vehicleName = v;
      else if (a == "--result-shm") resultName = v;
      else if (a == "--fps") fps = std::stod(v);
      else if (a == "--frames") {
        frames = std::stoi(v); require(frames > 0, "Invalid frame count");
      } else if (a == "--drop") drop = v;
      else throw std::runtime_error("Unknown option: " + a);
    }
    require(!scenePath.empty() && !assets.empty() && !rigPath.empty(),
            "--scene, --assets and --rig are required");
    require(std::isfinite(fps) && fps > 0 && fps <= 120, "Invalid replay FPS");
    require(validShmName(vehicleName) && validShmName(resultName), "Invalid shm name");
    require(!step || drop.empty(), "--step cannot be combined with --drop");
    const auto cfg = liveConfig(assets, rigPath, true);
    require(drop.empty() || std::find(liveCameras.begin(),liveCameras.end(),drop) != liveCameras.end(),
            "Unknown dropped camera");
    LiveLock lock(fs::path("/tmp") / ("meteor_replay_" + vehicleName.substr(1) + ".lock"));
    Scene scene(scenePath, assets, frames, true);
    std::array<std::unique_ptr<meteor_tap::Writer>,8> writers;
    for (size_t i = 0; i < 8; ++i)
      if (!cfg.rig.slots[i].absent) {
        require(cfg.rig.slots[i].shm != vehicleName &&
                    cfg.rig.slots[i].shm != resultName, "Overlapping shm channels");
        writers[i] = std::make_unique<meteor_tap::Writer>(
            cfg.rig.slots[i].shm, liveCameras[i], "replay", false);
      }
    meteor_live::VehicleWriter vehicle(vehicleName, "replay");
    std::unique_ptr<meteor_live::ShmObject<MeteorResultHeader>> results;
    if (step) results = std::make_unique<meteor_live::ShmObject<MeteorResultHeader>>(resultName,false);
    auto result = std::make_unique<MeteorResultFrame>();
    uint64_t ack = 0, written = 0;
    auto tick = std::chrono::steady_clock::now();
    const auto period = std::chrono::nanoseconds(int64_t(1e9/fps));
    std::cout << "REPLAY_READY predecoded=" << scene.frames.size()
              << " mode=" << (step?"step":"clocked") << " fps=" << fps << std::endl;
    do {
      for (const auto &frame : scene.frames) {
        if (stopped) break;
        if (!step) std::this_thread::sleep_until(tick);
        vehicle.Write(frame.speed);
        const auto ts = meteor_tap::NowNs();
        const uint64_t seq = uint64_t(frame.index)+1;
        for (size_t i = 0; i < 8; ++i) {
          if (!writers[i] || liveCameras[i] == drop) continue;
          const auto lease = writers[i]->Begin();
          std::memcpy(lease.host, frame.rgb.data()+i*METEOR_TAP_FRAME_BYTES,
                      METEOR_TAP_FRAME_BYTES);
          writers[i]->Commit(lease, seq, ts, 1, 100);
        }
        ++written;
        if (step) {
          const auto waitStart = now();
          bool received = false;
          while (!stopped && now()-waitStart < 20) {
            if (meteor_live::ReadResult(results->get(),*result) && result->frame_id > ack &&
                result->publish_ts_ns >= ts) {
              bool matching = true;
              for (size_t i = 0; i < 8; ++i)
                if (writers[i] && (result->cam_hub_seq[i] != seq ||
                                  result->cam_state[i] != METEOR_CAM_OK))
                  matching = false;
              if (matching) { ack = result->frame_id; received = true; break; }
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(2));
          }
          require(stopped || received, "Timed out waiting for replay result " + std::to_string(seq));
        } else {
          tick += period;
          if (std::chrono::steady_clock::now() > tick+4*period)
            tick = std::chrono::steady_clock::now();
        }
        if (written % 20 == 0) std::cout << "REPLAY_SENT " << written << std::endl;
      }
    } while (loop && !stopped);
    std::cout << "REPLAY_DONE " << written << std::endl;
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "Replay error: " << e.what() << '\n'; return 1;
  }
}
