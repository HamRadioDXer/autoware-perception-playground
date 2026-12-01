#include "decode.hpp"
#include <cmath>
#include <iostream>
#include <stdexcept>

void check(bool v, const char *why) {
  if (!v)
    throw std::runtime_error(why);
}
float logit(float p) { return std::log(p / (1 - p)); }
int main() {
  // Two separated peaks in one raw heatmap: a lower threshold must recover
  // a box omitted by the first view without another network invocation.
  std::vector<float> hm(15, -30), reg(6 * 15, 0);
  hm[0] = logit(.8f);
  hm[14] = logit(.2f);
  auto high = decode_boxes(hm.data(), reg.data(), 1, 3, 5, .3f, 64);
  auto low = decode_boxes(hm.data(), reg.data(), 1, 3, 5, .1f, 64);
  check(high.size() == 1 && low.size() == 2,
        "threshold replay lost a raw candidate");
  check(high[0].x == low[0].x && high[0].yaw == low[0].yaw,
        "threshold changed retained geometry");
  check(std::fabs(low[1].x - 79.2f) < 1e-4f &&
            std::fabs(low[1].y - 48.4f) < 1e-4f,
        "BEV coordinate contract");
  // Camera 2D detections have one generic light class, never a per-box color.
  std::array<std::vector<float>, 3> h, r;
  std::array<Scale2D, 3> scales;
  for (int i = 0; i < 3; ++i) {
    h[i].assign(10 * 15, -30);
    r[i].assign(4 * 15, 0);
    scales[i] = {h[i].data(), r[i].data(), 1, 10, 3, 5};
  }
  h[0][8 * 15] = logit(.9f);
  h[0][8 * 15 + 14] = logit(.2f);
  auto a = decode_boxes2d_ms(scales, .3f, 48),
       b = decode_boxes2d_ms(scales, .1f, 48);
  check(a.size() == 1 && a[0].size() == 1 && b[0].size() == 2,
        "2D threshold replay");
  check(a[0][0].cls == 8 && a[0][0].w == 4 && b[0][1].cx == 16,
        "2D class/stride contract");
  std::cout << "teaching decode contract: PASS\n";
}
