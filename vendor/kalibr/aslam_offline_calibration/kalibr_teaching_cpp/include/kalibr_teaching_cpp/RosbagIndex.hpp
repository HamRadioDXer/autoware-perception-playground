#pragma once

#include <opencv2/core.hpp>

#include <cstdint>
#include <functional>
#include <string>
#include <vector>

namespace kalibr_teaching_cpp {

struct TopicInfo {
  std::string name;
  std::string type;
  uint64_t count = 0;
};

struct FrameEntry {
  size_t index = 0;
  uint64_t timestamp_nsec = 0;
  // A lightweight locator, never a serialized image payload.
  std::string storage_file;
  int64_t row_id = 0;
};

/// Index one image topic in a rosbag2 directory (sqlite3).
class RosbagIndex {
 public:
  bool open(const std::string& bag_path);
  void close();

  const std::string& bagPath() const { return bag_path_; }
  std::vector<TopicInfo> imageTopics() const;
  bool loadTopic(const std::string& topic);

  size_t frameCount() const { return frames_.size(); }
  const std::string& activeTopic() const { return active_topic_; }
  const std::string& messageType() const { return message_type_; }

  const FrameEntry& frameAt(size_t index) const;
  std::string serializedFrame(size_t index) const;
  cv::Mat decodeFrame(size_t index);
  void setCancelCheck(std::function<bool()> check) { canceled_ = std::move(check); }
  void checkCanceled() const;

  std::string lastError() const { return last_error_; }

 private:
  bool isImageType(const std::string& type) const;
  cv::Mat decodeImageMessage(const std::string& serialized);
  cv::Mat decodeCompressedMessage(const std::string& serialized);

  std::string bag_path_;
  std::string active_topic_;
  std::string message_type_;
  std::vector<TopicInfo> all_topics_;
  std::vector<FrameEntry> frames_;
  std::string last_error_;
  std::function<bool()> canceled_;
};

}  // namespace kalibr_teaching_cpp
