// Copyright 2020-2026 TIER IV, Inc. Adaptations 2026 Teaching Platform.
// SPDX-License-Identifier: Apache-2.0
// Source snapshot: fusion_ws/upstream and fusion_ws/sources.json.
// ROI confirmation: RoiDetectedObjectFusionNode::{preprocess,fuseObjectsOnImage,postprocess}.
// Prediction: PathGenerator::generateStraightPath, with calc_offset_pose expanded
// for planar tracked yaw. No labels, future poses or future observations enter here.
// Adaptations: one calibrated camera, JSON transport, explain each decision,
// keep out-of-FOV lidar objects as explicitly requested by the teaching course.
#include <nlohmann/json.hpp>
#include <algorithm>
#include <cmath>
#include <iostream>
#include <set>
#include <string>
using J = nlohmann::json;

double iou(const J & a, const J & b) {
  double w = std::max(0.0, std::min(double(a[2]), double(b[2]))-std::max(double(a[0]), double(b[0])));
  double h = std::max(0.0, std::min(double(a[3]), double(b[3]))-std::max(double(a[1]), double(b[1])));
  double area_a = std::max(0.0, double(a[2])-double(a[0]))*std::max(0.0,double(a[3])-double(a[1]));
  double area_b = std::max(0.0, double(b[2])-double(b[0]))*std::max(0.0,double(b[3])-double(b[1]));
  return w*h/std::max(1e-9,area_a+area_b-w*h);
}
bool compatible(const std::string & a, const std::string & b) {
  const std::set<std::string> vehicle{"CAR","TRUCK","BUS","TRAILER"};
  const std::set<std::string> vru{"PEDESTRIAN","BICYCLE","MOTORCYCLE"};
  return a==b || (vehicle.count(a) && vehicle.count(b)) || (vru.count(a) && vru.count(b));
}
J fuse(const J & input) {
  J output={{"objects",J::array()},{"associations",J::array()}};
  const auto & p=input.at("parameters");
  for (const auto & obj:input.at("objects")) {
    bool passthrough=double(obj.at("confidence")) > double(p.at("high_confidence"));
    const bool outside=obj.at("roi").is_null();
    double max_iou=0.; J match=nullptr;
    if (!outside) {
      for (const auto & roi:input.at("detections")) {
        if (!compatible(obj.at("label"),roi.at("label"))) continue;
        const double value=iou(obj.at("roi"),roi.at("bbox"));
        if (value>max_iou) {max_iou=value;match=roi.at("id");}
      }
    }
    const bool fused=max_iou > double(p.at("iou"));
    const bool enabled=p.at("enabled");
    const bool keep=!enabled || outside || passthrough || fused;
    const std::string reason=!enabled ? "fusion_disabled" : outside ? "lidar_only_outside_fov" : passthrough ? "lidar_high_confidence" : fused ? "camera_confirmed" : "camera_not_confirmed";
    J detail={{"object_id",obj.at("id")},{"detection_id",match},{"iou",max_iou},{"kept",keep},{"reason",reason},{"roi",obj.at("roi")}};
    output["associations"].push_back(detail);
    if (keep) {auto copy=obj;copy["association"]=detail;output["objects"].push_back(copy);}
  }
  return output;
}
J predict(const J & input) {
  J output=J::array();
  const double horizon=input.at("horizon"), interval=input.at("interval");
  if (!(horizon>=1. && horizon<=3. && interval>=.1 && interval<=.5)) throw std::runtime_error("invalid prediction range");
  for (auto object:input.at("tracks")) {
    const auto & pose=object.at("center"); const auto & twist=object.at("velocity_body");
    const double yaw=object.at("yaw"), c=std::cos(yaw),s=std::sin(yaw);
    J path=J::array();
    // Identical time discretisation and body-frame offset as generateStraightPath.
    for (double dt=0.;dt<horizon+.001;dt+=interval) {
      const double dx=double(twist[0])*dt,dy=double(twist[1])*dt;
      path.push_back({{"t",dt},{"position",{double(pose[0])+c*dx-s*dy,double(pose[1])+s*dx+c*dy,double(pose[2])}}});
    }
    object["prediction"]=path;output.push_back(object);
  }
  return output;
}
int main() {
  std::string line;
  while (std::getline(std::cin,line)) {
    try {
      if (line.size()>16*1024*1024) throw std::runtime_error("request too large");
      auto input=J::parse(line);
      auto result=input.at("operation")=="fusion" ? fuse(input) : input.at("operation")=="prediction" ? predict(input) : throw std::runtime_error("unknown operation");
      std::cout<<J{{"ok",true},{"result",result}}.dump()<<std::endl;
    } catch(const std::exception & e) {std::cout<<J{{"ok",false},{"error",e.what()}}.dump()<<std::endl;}
  }
}
