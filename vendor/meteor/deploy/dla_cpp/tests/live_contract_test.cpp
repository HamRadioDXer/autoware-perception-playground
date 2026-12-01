#include "live_input.hpp"
#include <functional>
using namespace md;
namespace {
int tests = 0;
void expect(bool ok, const char *name) {
  ++tests;
  require(ok,std::string("FAIL: ")+name);
}
void rejects(const std::function<void()> &f, const char *name) {
  bool failed = false;
  try { f(); } catch (const std::exception &) { failed = true; }
  expect(failed,name);
}
}
int main() {
  const auto root = fs::temp_directory_path()/("meteor_live_test_"+std::to_string(getpid()));
  std::vector<std::string> shm;
  try {
    require(!fs::exists(root),"Test directory collision");
    fs::create_directory(root);
    Json geometry = {{"cams",Json::object()}}, slots = Json::object();
    const Json K = {{400,0,384},{0,400,216},{0,0,1}};
    const Json T = {{1,0,0,0},{0,1,0,0},{0,0,1,0},{0,0,0,1}};
    for (size_t i = 0; i < 8; ++i) {
      const auto name = "/meteor_live_test_"+std::to_string(getpid())+"_"+std::to_string(i);
      shm.push_back(name);
      geometry["cams"][liveCameras[i]] = {{"K",K},{"T_ego_cam",T}};
      slots[liveCameras[i]] = {
        {"shm",name},{"source","replay"},{"group","A"},{"absent",false},
        {"K",{400,0,384,0,400,216,0,0,1}},
        {"T_ego_cam",{1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1}}};
    }
    writeJson(root/"calibration.json",geometry);
    Json files = Json::array();
    for (const std::string name : {"backbone_b4_dla_int8.engine","gpu_tail_int8.engine",
                                   "libmeteor_lift.so","libdla_normalize.so"}) {
      std::ofstream(root/name) << "fixture";
      files.push_back({{"name",name},{"sha256",sha256(root/name)}});
    }
    const auto digest = sha256(root/"calibration.json");
    files.push_back({{"name","calibration.json"},{"sha256",digest}});
    Json manifest = {{"calibration_domain","dataset_replay"},
                     {"camera_order",liveCameras},{"files",files}};
    writeJson(root/"assets.json",manifest);
    Json rig = {{"input_kind","replay"},{"calibration_sha256",digest},
                {"slots",slots},{"max_age_ms",150},{"group_skew_ms",10}};
    writeJson(root/"rig.json",rig);
    auto config = liveConfig(root,root/"rig.json",true);
    expect(config.rig.slots.size()==8,"valid bound replay configuration");
    rejects([&]{ liveConfig(root,root/"rig.json",false); },"reject demo engine in camera mode");
    auto bad = rig;
    bad["slots"][liveCameras[0]]["K"][0] = 401;
    writeJson(root/"bad.json",bad);
    rejects([&]{ liveConfig(root,root/"bad.json",true); },"reject changed intrinsics");
    bad = rig;
    bad["slots"][liveCameras[1]]["shm"] = shm[0];
    writeJson(root/"bad.json",bad);
    rejects([&]{ liveConfig(root,root/"bad.json",true); },"reject duplicated camera mapping");
    bad = rig; bad["calibration_sha256"] = "wrong";
    writeJson(root/"bad.json",bad);
    rejects([&]{ liveConfig(root,root/"bad.json",true); },"reject wrong calibration digest");
    auto modified = geometry;
    modified["cams"][liveCameras[0]]["K"][0][0] = 401;
    writeJson(root/"calibration.json",modified);
    rejects([&]{ liveConfig(root,root/"rig.json",true); },"reject changed calibration asset");
    writeJson(root/"calibration.json",geometry);

    std::array<std::unique_ptr<meteor_tap::Writer>,8> writers;
    for (size_t i = 0; i < 8; ++i)
      writers[i] = std::make_unique<meteor_tap::Writer>(shm[i],liveCameras[i],"replay",false);
    const auto vehicleName = "/meteor_live_test_vehicle_"+std::to_string(getpid());
    shm.push_back(vehicleName);
    meteor_live::VehicleWriter vehicle(vehicleName,"replay");
    LiveInput input(config,vehicleName);
    LivePacket packet;
    auto feed = [&](int64_t ts, uint64_t seq, int omit = -1) {
      vehicle.Write(4.25f);
      for (int i = 0; i < 8; ++i) {
        if (i == omit) continue;
        auto lease = writers[i]->Begin();
        std::memset(lease.host,i+1,METEOR_TAP_FRAME_BYTES);
        writers[i]->Commit(lease,seq,ts,1,100);
      }
    };
    expect(!input.next(packet),"empty rings pause inference");
    feed(meteor_tap::NowNs(),1);
    expect(input.next(packet),"read complete camera set");
    expect(packet.speed==4.25f && !packet.degraded,"read fresh speed");
    for (int i = 0; i < 8; ++i)
      expect(packet.rgb[i*METEOR_TAP_FRAME_BYTES]==i+1 &&
             packet.rgb[(i+1)*METEOR_TAP_FRAME_BYTES-1]==i+1,"correct camera pixel order");
    expect(!input.next(packet),"do not re-infer the same frames");
    // Fill the entire four-slot ring so no older valid frames remain.
    for (int i = 0; i < 4; ++i) feed(meteor_tap::NowNs()+10000000000LL,2+i);
    expect(!input.next(packet),"reject future timestamps");
    for (int i = 0; i < 4; ++i) feed(meteor_tap::NowNs()-2000000000LL,6+i);
    expect(!input.next(packet),"reject stale timestamps");
    feed(meteor_tap::NowNs(),10,3);
    expect(!input.next(packet),"missing configured camera pauses whole group");
    feed(meteor_tap::NowNs(),11);
    expect(input.next(packet),"resume after camera data recovers");
    {
      auto skewed = config;
      skewed.sources[0] = "video0";
      LiveInput wrong(skewed,vehicleName);
      expect(!wrong.next(packet),"reject source identity mismatch");
    }
    {
      meteor_tap::Writer replaced(shm[0],liveCameras[0],"video0",false);
      auto lease = replaced.Begin();
      std::memset(lease.host,1,METEOR_TAP_FRAME_BYTES);
      replaced.Commit(lease,12,meteor_tap::NowNs(),1,100);
      expect(!input.next(packet),"reject identity change in an existing shm inode");
      expect(input.states[0]=="identity_mismatch","report identity mismatch");
    }
    MeteorVehicle v{};
    v.magic=METEOR_VEHICLE_MAGIC; v.abi=METEOR_LIVE_ABI; v.seq=2;
    float speed=0;
    const auto n = meteor_tap::NowNs();
    v.stamp_ns=n+100; v.longitudinal_mps=1;
    expect(!liveSpeed(&v,n,1000,speed),"reject future vehicle timestamp");
    v.stamp_ns=n; v.longitudinal_mps=NAN;
    expect(!liveSpeed(&v,n,1000,speed),"reject NaN vehicle speed");
    v.longitudinal_mps=2;
    expect(liveSpeed(&v,n,1000,speed) && speed==2,"accept valid vehicle speed");
    for (const auto &name : shm) shm_unlink(name.c_str());
    fs::remove_all(root);
    std::cout << "PASS " << tests << " contract and shared-memory checks\n";
    return 0;
  } catch (const std::exception &e) {
    for (const auto &name : shm) shm_unlink(name.c_str());
    fs::remove_all(root);
    std::cerr << e.what() << '\n'; return 1;
  }
}
