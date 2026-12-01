#include "kalibr_teaching_cpp/RosbagIndex.hpp"

#include <algorithm>
#include <memory>
#include <stdexcept>
#include <QDir>
#include <sqlite3.h>
#include <rosbag2_storage/metadata_io.hpp>
#include <rosbag2_cpp/reader.hpp>
#include <rosbag2_storage/storage_options.hpp>
#include <rclcpp/serialization.hpp>
#include <sensor_msgs/msg/compressed_image.hpp>
#include <sensor_msgs/msg/image.hpp>
#include <sensor_msgs/image_encodings.hpp>
#include <cv_bridge/cv_bridge.h>

namespace kalibr_teaching_cpp {

namespace {
using Database = std::unique_ptr<sqlite3, decltype(&sqlite3_close)>;
using Statement = std::unique_ptr<sqlite3_stmt, decltype(&sqlite3_finalize)>;
Database readOnlyDatabase(const std::string &path) {
  sqlite3 *db = nullptr;
  const int rc = sqlite3_open_v2(path.c_str(), &db, SQLITE_OPEN_READONLY, nullptr);
  Database result(db, sqlite3_close);
  if (rc != SQLITE_OK) throw std::runtime_error("无法只读打开 Bag 数据库: " + path);
  sqlite3_busy_timeout(db, 1000);
  return result;
}
Statement prepare(sqlite3 *db, const char *sql) {
  sqlite3_stmt *statement = nullptr;
  if (sqlite3_prepare_v2(db, sql, -1, &statement, nullptr) != SQLITE_OK)
    throw std::runtime_error(sqlite3_errmsg(db));
  return Statement(statement, sqlite3_finalize);
}
}

void RosbagIndex::checkCanceled() const {
  if (canceled_ && canceled_()) throw std::runtime_error("操作已取消");
}

static rosbag2_cpp::ConverterOptions defaultConverter() {
  rosbag2_cpp::ConverterOptions opts;
  opts.input_serialization_format = "cdr";
  opts.output_serialization_format = "cdr";
  return opts;
}

bool RosbagIndex::isImageType(const std::string& type) const {
  return type == "sensor_msgs/msg/Image" || type == "sensor_msgs/msg/CompressedImage";
}

bool RosbagIndex::open(const std::string& bag_path) {
  close();
  bag_path_ = bag_path;
  all_topics_.clear();
  last_error_.clear();

  try {
    rosbag2_cpp::Reader reader;
    rosbag2_storage::StorageOptions storage_options;
    storage_options.uri = bag_path;
    storage_options.storage_id = "sqlite3";
    reader.open(storage_options, defaultConverter());

    for (const auto& meta : reader.get_all_topics_and_types()) {
      TopicInfo info;
      info.name = meta.name;
      info.type = meta.type;
      info.count = 0;
      all_topics_.push_back(info);
    }
    reader.close();
    return true;
  } catch (const std::exception& e) {
    last_error_ = e.what();
    return false;
  }
}

void RosbagIndex::close() {
  frames_.clear();
  all_topics_.clear();
  bag_path_.clear();
  active_topic_.clear();
  message_type_.clear();
}

std::vector<TopicInfo> RosbagIndex::imageTopics() const {
  std::vector<TopicInfo> out;
  for (const auto& t : all_topics_) {
    if (isImageType(t.type)) out.push_back(t);
  }
  return out;
}

bool RosbagIndex::loadTopic(const std::string& topic) {
  frames_.clear();
  active_topic_ = topic;
  message_type_.clear();
  last_error_.clear();

  for (const auto& t : all_topics_) {
    if (t.name == topic) {
      message_type_ = t.type;
      break;
    }
  }
  if (message_type_.empty()) {
    last_error_ = "Topic not found: " + topic;
    return false;
  }

  try {
    const auto metadata = rosbag2_storage::MetadataIo().read_metadata(bag_path_);
    if (metadata.storage_identifier != "sqlite3" || !metadata.compression_format.empty())
      throw std::runtime_error("目前支持未启用 Bag 存储压缩的 SQLite3；图像 CompressedImage 消息可正常读取");
    for (const auto &relative : metadata.relative_file_paths) {
      checkCanceled();
      const auto path = QDir(QString::fromStdString(bag_path_))
                            .absoluteFilePath(QString::fromStdString(relative)).toStdString();
      auto db = readOnlyDatabase(path);
      auto query = prepare(db.get(), "SELECT m.id, m.timestamp FROM messages m JOIN topics t ON m.topic_id=t.id WHERE t.name=? ORDER BY m.timestamp, m.id");
      sqlite3_bind_text(query.get(), 1, topic.c_str(), -1, SQLITE_TRANSIENT);
      int rc;
      while ((rc = sqlite3_step(query.get())) == SQLITE_ROW) {
        checkCanceled();
        FrameEntry entry;
        entry.timestamp_nsec = sqlite3_column_int64(query.get(), 1);
        entry.storage_file = path;
        entry.row_id = sqlite3_column_int64(query.get(), 0);
        frames_.push_back(std::move(entry));
      }
      if (rc != SQLITE_DONE) throw std::runtime_error(sqlite3_errmsg(db.get()));
    }
    // Stable ties preserve metadata file order, then SQLite row order.
    std::stable_sort(frames_.begin(), frames_.end(),
              [](const FrameEntry& a, const FrameEntry& b) {
                return a.timestamp_nsec < b.timestamp_nsec;
              });
    for (size_t i = 0; i < frames_.size(); ++i) frames_[i].index = i;
    return true;
  } catch (const std::exception& e) {
    frames_.clear();
    last_error_ = e.what();
    return false;
  }
}

const FrameEntry& RosbagIndex::frameAt(size_t index) const { return frames_.at(index); }

std::string RosbagIndex::serializedFrame(size_t index) const {
  checkCanceled();
  const auto &entry = frameAt(index);
  auto db = readOnlyDatabase(entry.storage_file);
  auto query = prepare(db.get(), "SELECT data FROM messages WHERE id=?");
  sqlite3_bind_int64(query.get(), 1, entry.row_id);
  if (sqlite3_step(query.get()) != SQLITE_ROW)
    throw std::runtime_error("原始 Bag 已变更或消息不存在，请重新打开数据源");
  const auto *bytes = static_cast<const char *>(sqlite3_column_blob(query.get(), 0));
  const int size = sqlite3_column_bytes(query.get(), 0);
  if (!bytes || size <= 0) throw std::runtime_error("图像消息为空");
  return std::string(bytes, size);
}

cv::Mat RosbagIndex::decodeImageMessage(const std::string& serialized) {
  rclcpp::SerializedMessage serialized_msg(serialized.size());
  auto& rcl = serialized_msg.get_rcl_serialized_message();
  memcpy(rcl.buffer, serialized.data(), serialized.size());
  rcl.buffer_length = serialized.size();

  sensor_msgs::msg::Image msg;
  rclcpp::Serialization<sensor_msgs::msg::Image> ser;
  ser.deserialize_message(&serialized_msg, &msg);

  try {
  if (msg.encoding == "rgb8") {
    cv_bridge::CvImageConstPtr cv_ptr = cv_bridge::toCvCopy(msg, "rgb8");
    cv::Mat gray;
    cv::cvtColor(cv_ptr->image, gray, cv::COLOR_RGB2GRAY);
    return gray;
  }
  if (msg.encoding == "rgba8") {
    cv_bridge::CvImageConstPtr cv_ptr = cv_bridge::toCvCopy(msg, "rgba8");
    cv::Mat gray;
    cv::cvtColor(cv_ptr->image, gray, cv::COLOR_RGBA2GRAY);
    return gray;
  }
  if (msg.encoding == "bgr8" || msg.encoding == "8UC3") {
    cv_bridge::CvImageConstPtr cv_ptr = cv_bridge::toCvCopy(msg, "bgr8");
    cv::Mat gray;
    cv::cvtColor(cv_ptr->image, gray, cv::COLOR_BGR2GRAY);
    return gray;
  }
  cv_bridge::CvImageConstPtr cv_ptr =
      cv_bridge::toCvCopy(msg, sensor_msgs::image_encodings::MONO8);
  return cv_ptr->image.clone();
  } catch (const cv_bridge::Exception& e) {
    last_error_ = e.what();
    return cv::Mat();
  }
}

cv::Mat RosbagIndex::decodeCompressedMessage(const std::string& serialized) {
  rclcpp::SerializedMessage serialized_msg(serialized.size());
  auto& rcl = serialized_msg.get_rcl_serialized_message();
  memcpy(rcl.buffer, serialized.data(), serialized.size());
  rcl.buffer_length = serialized.size();

  sensor_msgs::msg::CompressedImage msg;
  rclcpp::Serialization<sensor_msgs::msg::CompressedImage> ser;
  ser.deserialize_message(&serialized_msg, &msg);

  try {
    cv_bridge::CvImageConstPtr cv_ptr = cv_bridge::toCvCopy(msg, "mono8");
    return cv_ptr->image.clone();
  } catch (const cv_bridge::Exception& e) {
    last_error_ = e.what();
    return cv::Mat();
  }
}

cv::Mat RosbagIndex::decodeFrame(size_t index) {
  last_error_.clear();
  try {
  const auto serialized = serializedFrame(index);
  if (message_type_.find("CompressedImage") != std::string::npos) {
    return decodeCompressedMessage(serialized);
  }
  return decodeImageMessage(serialized);
  } catch (const std::exception &e) {
    last_error_ = e.what();
    return {};
  }
}

}  // namespace kalibr_teaching_cpp
