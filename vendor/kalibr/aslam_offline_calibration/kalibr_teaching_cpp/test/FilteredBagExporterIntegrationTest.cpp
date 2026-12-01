#include "kalibr_teaching_cpp/FilteredBagExporter.hpp"

#include <algorithm>
#include <cstring>
#include <iostream>
#include <set>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include <QTemporaryDir>
#include <QDir>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include "TestBagFactory.hpp"
#include <rclcpp/serialization.hpp>
#include <rcutils/allocator.h>
#include <rosbag2_cpp/reader.hpp>
#include <rosbag2_cpp/writer.hpp>
#include <sensor_msgs/msg/image.hpp>

namespace {

constexpr const char *kTopic = "/camera/image_raw";

rosbag2_cpp::ConverterOptions converterOptions() {
  rosbag2_cpp::ConverterOptions options;
  options.input_serialization_format = "cdr";
  options.output_serialization_format = "cdr";
  return options;
}

std::shared_ptr<rosbag2_storage::SerializedBagMessage>
makeMessage(uint64_t header_timestamp, uint64_t bag_timestamp, uint8_t pixel) {
  sensor_msgs::msg::Image image;
  image.header.stamp.sec =
      static_cast<int32_t>(header_timestamp / 1000000000ULL);
  image.header.stamp.nanosec =
      static_cast<uint32_t>(header_timestamp % 1000000000ULL);
  image.height = 1;
  image.width = 1;
  image.encoding = "mono8";
  image.step = 1;
  image.data = {pixel};

  rclcpp::SerializedMessage serialized;
  rclcpp::Serialization<sensor_msgs::msg::Image> serializer;
  serializer.serialize_message(&image, &serialized);
  const auto &rcl = serialized.get_rcl_serialized_message();

  auto message = std::make_shared<rosbag2_storage::SerializedBagMessage>();
  message->topic_name = kTopic;
  message->time_stamp = bag_timestamp;
  message->serialized_data = std::make_shared<rcutils_uint8_array_t>();
  rcutils_allocator_t allocator = rcutils_get_default_allocator();
  if (rcutils_uint8_array_init(message->serialized_data.get(),
                               rcl.buffer_length,
                               &allocator) != RCUTILS_RET_OK) {
    throw std::runtime_error("buffer allocation failed");
  }
  std::memcpy(message->serialized_data->buffer, rcl.buffer, rcl.buffer_length);
  message->serialized_data->buffer_length = rcl.buffer_length;
  return message;
}

void writeBag(const std::string &path,
              const std::vector<std::pair<uint64_t, uint8_t>> &frames) {
  rosbag2_cpp::Writer writer;
  rosbag2_storage::StorageOptions options;
  options.uri = path;
  options.storage_id = "sqlite3";
  writer.open(options, converterOptions());
  rosbag2_storage::TopicMetadata topic;
  topic.name = kTopic;
  topic.type = "sensor_msgs/msg/Image";
  topic.serialization_format = "cdr";
  writer.create_topic(topic);
  for (const auto &frame : frames) {
    writer.write(makeMessage(frame.first, frame.first, frame.second));
  }
  writer.close();
}

kalibr_teaching_cpp::SelectedFramesModel
selectAll(const kalibr_teaching_cpp::RosbagIndex &index) {
  kalibr_teaching_cpp::SelectedFramesModel model;
  for (size_t i = 0; i < index.frameCount(); ++i) {
    kalibr_teaching_cpp::SelectedFrame frame;
    frame.frame_index = i;
    frame.timestamp_nsec = index.frameAt(i).timestamp_nsec;
    frame.detection_success = true;
    model.add(frame);
  }
  return model;
}

void verifyMergedBag(const std::string &path) {
  rosbag2_cpp::Reader reader;
  rosbag2_storage::StorageOptions options;
  options.uri = path;
  options.storage_id = "sqlite3";
  reader.open(options, converterOptions());

  std::vector<uint64_t> header_timestamps;
  std::set<uint8_t> pixels;
  while (reader.has_next()) {
    const auto bag_message = reader.read_next();
    rclcpp::SerializedMessage serialized(
        bag_message->serialized_data->buffer_length);
    auto &rcl = serialized.get_rcl_serialized_message();
    std::memcpy(rcl.buffer, bag_message->serialized_data->buffer,
                bag_message->serialized_data->buffer_length);
    rcl.buffer_length = bag_message->serialized_data->buffer_length;
    sensor_msgs::msg::Image image;
    rclcpp::Serialization<sensor_msgs::msg::Image> serializer;
    serializer.deserialize_message(&serialized, &image);
    header_timestamps.push_back(static_cast<uint64_t>(image.header.stamp.sec) *
                                    1000000000ULL +
                                image.header.stamp.nanosec);
    pixels.insert(image.data.at(0));
  }
  reader.close();

  if (header_timestamps.size() != 3 || pixels != std::set<uint8_t>({1, 2, 3}) ||
      !std::is_sorted(header_timestamps.begin(), header_timestamps.end()) ||
      header_timestamps[2] <= header_timestamps[1]) {
    throw std::runtime_error("merged bag verification failed");
  }
}

} // namespace

int main() {
  try {
    QTemporaryDir temp;
    if (!temp.isValid())
      throw std::runtime_error("temporary directory failed");
    const std::string first = (temp.path() + "/first").toStdString();
    const std::string second = (temp.path() + "/second").toStdString();
    const std::string curated = (temp.path() + "/curated").toStdString();
    writeBag(first, {{10000000000ULL, 1}, {11000000000ULL, 2}});
    writeBag(second, {{1000000000ULL, 2}, {2000000000ULL, 3}});

    kalibr_teaching_cpp::RosbagIndex first_index;
    if (!first_index.open(first) || !first_index.loadTopic(kTopic)) {
      throw std::runtime_error(first_index.lastError());
    }
    auto first_selection = selectAll(first_index);
    kalibr_teaching_cpp::FilteredBagExporter exporter;
    std::string manifest;
    std::string error;
    if (!exporter.exportBag(first_index, first_selection, curated, manifest,
                            error)) {
      throw std::runtime_error(error);
    }

    kalibr_teaching_cpp::RosbagIndex second_index;
    if (!second_index.open(second) || !second_index.loadTopic(kTopic)) {
      throw std::runtime_error(second_index.lastError());
    }
    auto second_selection = selectAll(second_index);
    int appended = 0;
    int skipped = 0;
    if (!exporter.appendToBag(second_index, second_selection, curated, kTopic,
                              appended, skipped, manifest, error)) {
      throw std::runtime_error(error);
    }
    if (appended != 1 || skipped != 1) {
      throw std::runtime_error("unexpected append/dedup counts");
    }
    verifyMergedBag(curated);
    // Existing export destinations must remain untouched, including append backups.
    if (exporter.exportBag(first_index,first_selection,curated,manifest,error))
      throw std::runtime_error("export unexpectedly overwrote existing bag");
    verifyMergedBag(curated);
    QFile manifestFile(QString::fromStdString(curated)+"/selected_frames.json");
    if (!manifestFile.open(QIODevice::ReadOnly)) throw std::runtime_error("manifest missing");
    const auto backup=QJsonDocument::fromJson(manifestFile.readAll()).object().value("previous_bag_backup").toString();
    if (backup.isEmpty() || !QFile::exists(backup+"/metadata.yaml")) throw std::runtime_error("append backup missing");
    first_index.setCancelCheck([]{ return true; });
    const auto canceled=(temp.path()+"/canceled").toStdString();
    if (exporter.exportBag(first_index,first_selection,canceled,manifest,error) || QDir(QString::fromStdString(canceled)).exists())
      throw std::runtime_error("canceled export was committed");
    first_index.setCancelCheck({});
    const QString compressed=temp.path()+"/compressed";
    kalibr_test::makeBag(compressed,2,true);
    kalibr_teaching_cpp::RosbagIndex incompatible;
    if (!incompatible.open(compressed.toStdString()) || !incompatible.loadTopic("/camera/image")) throw std::runtime_error(incompatible.lastError());
    if (exporter.appendToBag(incompatible,selectAll(incompatible),curated,kTopic,appended,skipped,manifest,error))
      throw std::runtime_error("append accepted a different message type");
    verifyMergedBag(curated);
    std::cout << "PASS: appended=1 skipped=1 total=3" << std::endl;
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "FAIL: " << e.what() << std::endl;
    return 1;
  }
}
