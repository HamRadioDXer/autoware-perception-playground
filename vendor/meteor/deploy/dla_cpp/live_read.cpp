#include "live_input.hpp"
int main(int argc, char **argv) {
  using namespace md;
  try {
    std::string name = "/meteor_dla_result";
    bool allowStale = false;
    for (int i = 1; i < argc; ++i) {
      if (std::string(argv[i]) == "--allow-stale") allowStale = true;
      else { require(validShmName(argv[i]), "Expected a shared-memory name"); name = argv[i]; }
    }
    meteor_live::ShmObject<MeteorResultHeader> m(name,false);
    auto result = std::make_unique<MeteorResultFrame>();
    require(meteor_live::ReadResult(m.get(),*result), "No consistent result");
    const auto *h = m.get();
    const bool alive = h->owner_pid > 0 &&
                       (kill(h->owner_pid,0) == 0 || errno == EPERM);
    const bool sameBoot = strnlen(h->boot_id,sizeof h->boot_id) < sizeof h->boot_id &&
                         std::string(h->boot_id) == meteor_tap::BootId();
    const auto age = (meteor_tap::NowNs()-result->publish_ts_ns)/1e6;
    const bool fresh = alive && sameBoot && age >= 0 && age <= 500;
    require(allowStale || fresh, "Result writer is dead or result is stale (>500ms)");
    Json cameras = Json::array(), objects = Json::array();
    for (int i = 0; i < 8; ++i)
      cameras.push_back({{"name",liveCameras[i]}, {"state",result->cam_state[i]},
                         {"hub_sequence",result->cam_hub_seq[i]}});
    require(result->n_objects <= METEOR_MAX_OBJECTS, "Invalid object count");
    for (uint32_t i = 0; i < result->n_objects; ++i) {
      const auto &o = result->objects[i];
      objects.push_back({{"class",o.cls}, {"score",o.score}, {"x",o.x}, {"y",o.y},
                        {"length",o.length}, {"width",o.width}, {"yaw",o.yaw},
                        {"stationary",o.stationary}});
    }
    std::cout << Json{{"fresh",fresh},{"writer_alive",alive},{"age_ms",age},
      {"frame",result->frame_id},{"degraded",result->degraded},
      {"v0",result->v0},{"infer_ms",result->infer_ms},{"cameras",cameras},
      {"objects",objects},{"ego_mode",result->ego_mode},
      {"note","Predictions only; no vehicle actuation"}}.dump(2) << '\n';
    return 0;
  } catch (const std::exception &e) { std::cerr << e.what() << '\n'; return 1; }
}
