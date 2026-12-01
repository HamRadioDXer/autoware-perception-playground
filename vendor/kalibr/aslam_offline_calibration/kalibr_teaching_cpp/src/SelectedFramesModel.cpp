#include "kalibr_teaching_cpp/SelectedFramesModel.hpp"
#include <algorithm>

namespace kalibr_teaching_cpp {

bool SelectedFramesModel::remove(size_t frame_index, SelectedFrame *removed) {
  for (auto it = frames_.begin(); it != frames_.end(); ++it) {
    if (it->frame_index == frame_index) {
      if (removed) *removed = *it;
      frames_.erase(it);
      return true;
    }
  }
  return false;
}

void SelectedFramesModel::clear() { frames_.clear(); }

bool SelectedFramesModel::contains(size_t frame_index) const {
  for (const auto& f : frames_) {
    if (f.frame_index == frame_index) return true;
  }
  return false;
}

void SelectedFramesModel::add(const SelectedFrame& frame) {
  if (contains(frame.frame_index)) return;
  const auto position = std::lower_bound(frames_.begin(),frames_.end(),frame.frame_index,
      [](const SelectedFrame &f,size_t index){ return f.frame_index<index; });
  frames_.insert(position,frame);
}

}  // namespace kalibr_teaching_cpp
