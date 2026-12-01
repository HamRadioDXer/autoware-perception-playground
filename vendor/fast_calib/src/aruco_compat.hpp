#pragma once

#include <opencv2/aruco.hpp>
#include <opencv2/calib3d.hpp>
#include <opencv2/core/version.hpp>

// OpenCV 4.7 moved ArUco factories to value constructors. Keep the same
// dictionary, board coordinates and legacy detector on both supported APIs.
namespace fast_calib_aruco {
inline cv::Ptr<cv::aruco::Dictionary> dictionary() {
#if CV_VERSION_MAJOR > 4 || (CV_VERSION_MAJOR == 4 && CV_VERSION_MINOR >= 7)
  return cv::makePtr<cv::aruco::Dictionary>(
      cv::aruco::getPredefinedDictionary(cv::aruco::DICT_6X6_250));
#else
  return cv::aruco::getPredefinedDictionary(cv::aruco::DICT_6X6_250);
#endif
}

inline cv::Ptr<cv::aruco::Board> board(
    const std::vector<std::vector<cv::Point3f>>& corners,
    const cv::Ptr<cv::aruco::Dictionary>& dictionary,
    const std::vector<int>& ids) {
#if CV_VERSION_MAJOR > 4 || (CV_VERSION_MAJOR == 4 && CV_VERSION_MINOR >= 7)
  return cv::makePtr<cv::aruco::Board>(corners, *dictionary, ids);
#else
  return cv::aruco::Board::create(corners, dictionary, ids);
#endif
}
}  // namespace fast_calib_aruco
