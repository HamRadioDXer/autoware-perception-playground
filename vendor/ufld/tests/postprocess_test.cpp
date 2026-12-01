#include "ufldv2/detector.hpp"

#include <cmath>
#include <iostream>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <vector>

int main() {
  ufldv2::ModelConfig config;
  std::unordered_map<std::string, std::vector<float>> outputs;
  outputs["loc_row"].assign(
      static_cast<std::size_t>(config.num_grid_row * config.num_row * config.num_lanes),
      -10.0F);
  outputs["loc_col"].assign(
      static_cast<std::size_t>(config.num_grid_col * config.num_col * config.num_lanes),
      -10.0F);
  outputs["exist_row"].assign(
      static_cast<std::size_t>(2 * config.num_row * config.num_lanes), -10.0F);
  outputs["exist_col"].assign(
      static_cast<std::size_t>(2 * config.num_col * config.num_lanes), -10.0F);

  // Make inner-left lane 1 present on every row anchor at grid cell 100.
  for (int anchor = 0; anchor < config.num_row; ++anchor) {
    outputs["exist_row"][static_cast<std::size_t>(
        (config.num_row + anchor) * config.num_lanes + 1)] = 10.0F;
    outputs["loc_row"][static_cast<std::size_t>(
        (100 * config.num_row + anchor) * config.num_lanes + 1)] = 10.0F;
  }

  const auto lanes = ufldv2::DecodeLanes(outputs, 1600, 800, config);
  if (lanes.size() != 1 || lanes.front().id != 1 ||
      lanes.front().points.size() != 72) {
    throw std::runtime_error("Expected one complete row-anchor lane");
  }
  const float expected_x = 100.5F / 199.0F * 1600.0F;
  if (std::fabs(lanes.front().points.front().x - expected_x) > 0.1F ||
      std::fabs(lanes.front().points.front().y - 336.0F) > 0.1F ||
      std::fabs(lanes.front().points.back().y - 800.0F) > 0.1F) {
    throw std::runtime_error("Decoded lane coordinates are incorrect");
  }
  std::cout << "postprocess test passed\n";
  return 0;
}
