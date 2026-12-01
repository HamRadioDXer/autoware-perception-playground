#pragma once

#include "kalibr_teaching_cpp/RosbagIndex.hpp"
#include "kalibr_teaching_cpp/SelectedFramesModel.hpp"

#include <string>

namespace kalibr_teaching_cpp {

class FilteredBagExporter {
public:
  bool exportBag(const RosbagIndex &index, const SelectedFramesModel &model,
                 const std::string &output_dir, std::string &manifest_path,
                 std::string &error);

  bool appendToBag(const RosbagIndex &index, const SelectedFramesModel &model,
                   const std::string &curated_dir,
                   const std::string &curated_topic, int &appended_count,
                   int &skipped_duplicates, std::string &manifest_path,
                   std::string &error);
};

} // namespace kalibr_teaching_cpp
