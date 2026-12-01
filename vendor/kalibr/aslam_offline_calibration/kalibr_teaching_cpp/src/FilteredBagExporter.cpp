#include "kalibr_teaching_cpp/FilteredBagExporter.hpp"

#include <algorithm>
#include <cstring>
#include <fstream>
#include <limits>
#include <stdexcept>
#include <vector>

#include <QCryptographicHash>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSaveFile>
#include <QSet>
#include <QUuid>
#include <rclcpp/serialization.hpp>
#include <rcutils/allocator.h>
#include <rosbag2_cpp/reader.hpp>
#include <rosbag2_cpp/writer.hpp>
#include <rosbag2_storage/serialized_bag_message.hpp>
#include <sensor_msgs/msg/compressed_image.hpp>
#include <sensor_msgs/msg/image.hpp>

namespace kalibr_teaching_cpp {
namespace {

constexpr uint64_t kMinimumFrameGapNsec = 1000000ULL;

struct BagRecord {
  std::string topic;
  uint64_t timestamp_nsec = 0;
  std::string serialized;
};

struct ParsedImage {
  QByteArray fingerprint;
  uint64_t header_timestamp_nsec = 0;
  std::string serialized;
};

rosbag2_cpp::ConverterOptions defaultConverter() {
  rosbag2_cpp::ConverterOptions options;
  options.input_serialization_format = "cdr";
  options.output_serialization_format = "cdr";
  return options;
}

uint64_t stampToNsec(const builtin_interfaces::msg::Time &stamp) {
  if (stamp.sec < 0)
    return 0;
  return static_cast<uint64_t>(stamp.sec) * 1000000000ULL + stamp.nanosec;
}

void setStamp(builtin_interfaces::msg::Time &stamp, uint64_t timestamp_nsec) {
  stamp.sec = static_cast<int32_t>(timestamp_nsec / 1000000000ULL);
  stamp.nanosec = static_cast<uint32_t>(timestamp_nsec % 1000000000ULL);
}

template <typename MessageT>
bool deserializeMessage(const std::string &serialized, MessageT &message,
                        std::string &error) {
  try {
    rclcpp::SerializedMessage input(serialized.size());
    auto &rcl = input.get_rcl_serialized_message();
    std::memcpy(rcl.buffer, serialized.data(), serialized.size());
    rcl.buffer_length = serialized.size();
    rclcpp::Serialization<MessageT> serializer;
    serializer.deserialize_message(&input, &message);
    return true;
  } catch (const std::exception &e) {
    error = e.what();
    return false;
  }
}

template <typename MessageT>
std::string serializeMessage(const MessageT &message) {
  rclcpp::SerializedMessage output;
  rclcpp::Serialization<MessageT> serializer;
  serializer.serialize_message(&message, &output);
  const auto &rcl = output.get_rcl_serialized_message();
  return std::string(reinterpret_cast<const char *>(rcl.buffer),
                     rcl.buffer_length);
}

void addBytes(QCryptographicHash &hash, const void *data, size_t size) {
  hash.addData(reinterpret_cast<const char *>(data), static_cast<int>(size));
}

bool parseImage(const std::string &serialized, const std::string &type,
                bool replace_timestamp, uint64_t replacement_timestamp,
                ParsedImage &parsed, std::string &error) {
  QCryptographicHash hash(QCryptographicHash::Sha256);
  if (type == "sensor_msgs/msg/Image") {
    sensor_msgs::msg::Image message;
    if (!deserializeMessage(serialized, message, error))
      return false;
    hash.addData(message.encoding.data(),
                 static_cast<int>(message.encoding.size()));
    addBytes(hash, &message.height, sizeof(message.height));
    addBytes(hash, &message.width, sizeof(message.width));
    addBytes(hash, &message.step, sizeof(message.step));
    if (!message.data.empty())
      addBytes(hash, message.data.data(), message.data.size());
    parsed.header_timestamp_nsec = stampToNsec(message.header.stamp);
    if (replace_timestamp) {
      setStamp(message.header.stamp, replacement_timestamp);
      parsed.header_timestamp_nsec = replacement_timestamp;
      parsed.serialized = serializeMessage(message);
    } else {
      parsed.serialized.clear();
    }
  } else if (type == "sensor_msgs/msg/CompressedImage") {
    sensor_msgs::msg::CompressedImage message;
    if (!deserializeMessage(serialized, message, error))
      return false;
    hash.addData(message.format.data(),
                 static_cast<int>(message.format.size()));
    if (!message.data.empty())
      addBytes(hash, message.data.data(), message.data.size());
    parsed.header_timestamp_nsec = stampToNsec(message.header.stamp);
    if (replace_timestamp) {
      setStamp(message.header.stamp, replacement_timestamp);
      parsed.header_timestamp_nsec = replacement_timestamp;
      parsed.serialized = serializeMessage(message);
    } else {
      parsed.serialized.clear();
    }
  } else {
    error = "不支持追加的图像消息类型: " + type;
    return false;
  }
  parsed.fingerprint = hash.result();
  return true;
}

std::shared_ptr<rosbag2_storage::SerializedBagMessage>
makeBagMessage(const std::string &topic, uint64_t timestamp_nsec,
               const std::string &serialized) {
  auto message = std::make_shared<rosbag2_storage::SerializedBagMessage>();
  message->topic_name = topic;
  message->time_stamp = timestamp_nsec;
  message->serialized_data = std::shared_ptr<rcutils_uint8_array_t>(
      new rcutils_uint8_array_t(rcutils_get_zero_initialized_uint8_array()),
      [](rcutils_uint8_array_t *data) {
        if (rcutils_uint8_array_fini(data) != RCUTILS_RET_OK) { /* best-effort cleanup */ }
        delete data;
      });
  rcutils_allocator_t allocator = rcutils_get_default_allocator();
  if (rcutils_uint8_array_init(message->serialized_data.get(),
                               serialized.size(),
                               &allocator) != RCUTILS_RET_OK) {
    throw std::runtime_error("无法分配 rosbag 序列化缓冲区");
  }
  std::memcpy(message->serialized_data->buffer, serialized.data(),
              serialized.size());
  message->serialized_data->buffer_length = serialized.size();
  return message;
}

bool writeJson(const QString &path, const QJsonObject &object,
               std::string &error) {
  QSaveFile file(path);
  if (!file.open(QIODevice::WriteOnly)) {
    error = "无法写入清单: " + path.toStdString();
    return false;
  }
  file.write(QJsonDocument(object).toJson(QJsonDocument::Indented));
  if (!file.commit()) {
    error = "无法提交清单: " + path.toStdString();
    return false;
  }
  return true;
}

} // namespace

bool FilteredBagExporter::exportBag(const RosbagIndex &index,
                                    const SelectedFramesModel &model,
                                    const std::string &output_dir,
                                    std::string &manifest_path,
                                    std::string &error) {
  if (model.count() == 0) {
    error = "没有已接受的帧";
    return false;
  }

  const QString out_q = QString::fromStdString(output_dir);
  if (QFileInfo::exists(out_q)) {
    error = "导出目录已存在，不会覆盖。请选择新目录，或使用追加功能: " + output_dir;
    return false;
  }
  const QString staging = out_q + ".partial-" + QUuid::createUuid().toString(QUuid::Id128);

  try {
    rosbag2_cpp::Writer writer;
    rosbag2_storage::StorageOptions storage_options;
    storage_options.uri = staging.toStdString();
    storage_options.storage_id = "sqlite3";
    writer.open(storage_options, defaultConverter());

    rosbag2_storage::TopicMetadata meta;
    meta.name = index.activeTopic();
    meta.type = index.messageType();
    meta.serialization_format = "cdr";
    writer.create_topic(meta);

    for (const auto &selected : model.frames()) {
      index.checkCanceled();
      const FrameEntry &entry = index.frameAt(selected.frame_index);
      writer.write(makeBagMessage(index.activeTopic(), entry.timestamp_nsec,
                                  index.serializedFrame(selected.frame_index)));
    }
    writer.close();

    manifest_path = output_dir + "/selected_frames.json";
    QJsonObject root;
    root.insert("source_bag", QString::fromStdString(index.bagPath()));
    root.insert("topic", QString::fromStdString(index.activeTopic()));
    root.insert("message_type", QString::fromStdString(index.messageType()));
    QJsonArray frames;
    for (const auto &frame : model.frames()) {
      QJsonObject item;
      item.insert("index", static_cast<int>(frame.frame_index));
      item.insert("timestamp_nsec", QString::number(frame.timestamp_nsec));
      item.insert("success", frame.detection_success);
      frames.append(item);
    }
    root.insert("frames", frames);
    if (!writeJson(staging + "/selected_frames.json", root, error))
      throw std::runtime_error(error);
    index.checkCanceled();
    if (!QDir().rename(staging, out_q))
      throw std::runtime_error("无法提交导出目录（目录已存在或权限不足）");
    return true;
  } catch (const std::exception &e) {
    QDir(staging).removeRecursively();
    error = e.what();
    return false;
  }
}

bool FilteredBagExporter::appendToBag(
    const RosbagIndex &index, const SelectedFramesModel &model,
    const std::string &curated_dir, const std::string &curated_topic,
    int &appended_count, int &skipped_duplicates, std::string &manifest_path,
    std::string &error) {
  appended_count = 0;
  skipped_duplicates = 0;
  if (model.count() == 0) {
    error = "没有已接受的补拍帧";
    return false;
  }
  if (curated_topic.empty()) {
    error = "无法识别精选 bag 的图像 topic";
    return false;
  }

  const QFileInfo target_info(QString::fromStdString(curated_dir));
  const QString parent_path = target_info.absolutePath();
  const QString target_name = target_info.fileName();
  const QString token = QUuid::createUuid().toString(QUuid::Id128);
  const QString temp_name = "." + target_name + "_merge_" + token;
  const QString backup_name = "." + target_name + "_backup_" + token;
  const QString temp_path = parent_path + "/" + temp_name;
  const QString backup_path = parent_path + "/" + backup_name;

  try {
    rosbag2_cpp::Reader reader;
    rosbag2_storage::StorageOptions read_options;
    read_options.uri = curated_dir;
    read_options.storage_id = "sqlite3";
    reader.open(read_options, defaultConverter());

    const auto topics = reader.get_all_topics_and_types();
    std::string curated_type;
    for (const auto &topic : topics) {
      if (topic.name == curated_topic) {
        curated_type = topic.type;
        break;
      }
    }
    if (curated_type.empty()) {
      error = "精选 bag 中找不到 topic: " + curated_topic;
      return false;
    }
    if (curated_type != index.messageType()) {
      error = "补拍消息类型与精选 bag 不一致: " + index.messageType() +
              " != " + curated_type;
      return false;
    }

    size_t existing_count = 0;
    QSet<QByteArray> fingerprints;
    uint64_t max_header_timestamp = 0;
    uint64_t max_bag_timestamp = 0;
    while (reader.has_next()) {
      index.checkCanceled();
      const auto message = reader.read_next();
      BagRecord record;
      record.topic = message->topic_name;
      record.timestamp_nsec = message->time_stamp;
      if (message->serialized_data &&
          message->serialized_data->buffer_length > 0) {
        record.serialized.assign(
            reinterpret_cast<const char *>(message->serialized_data->buffer),
            message->serialized_data->buffer_length);
      }
      if (record.topic == curated_topic) {
        ParsedImage parsed;
        if (!parseImage(record.serialized, curated_type, false, 0, parsed,
                        error))
          return false;
        fingerprints.insert(parsed.fingerprint);
        max_header_timestamp =
            std::max(max_header_timestamp, parsed.header_timestamp_nsec);
      }
      max_bag_timestamp = std::max(max_bag_timestamp, record.timestamp_nsec);
      ++existing_count;
    }
    reader.close();

    std::vector<const SelectedFrame *> selected;
    selected.reserve(model.frames().size());
    for (const auto &frame : model.frames())
      selected.push_back(&frame);
    std::stable_sort(selected.begin(), selected.end(),
              [&index](const SelectedFrame *lhs, const SelectedFrame *rhs) {
                return index.frameAt(lhs->frame_index).timestamp_nsec <
                       index.frameAt(rhs->frame_index).timestamp_nsec;
              });

    struct PendingFrame {
      const SelectedFrame *selected = nullptr;
      const FrameEntry *entry = nullptr;
      ParsedImage parsed;
    };
    std::vector<PendingFrame> pending;
    uint64_t min_header_timestamp = std::numeric_limits<uint64_t>::max();
    uint64_t min_bag_timestamp = std::numeric_limits<uint64_t>::max();
    for (const SelectedFrame *frame : selected) {
      const FrameEntry &entry = index.frameAt(frame->frame_index);
      ParsedImage parsed;
      if (!parseImage(index.serializedFrame(frame->frame_index), curated_type, false, 0, parsed, error))
        return false;
      if (fingerprints.contains(parsed.fingerprint)) {
        ++skipped_duplicates;
        continue;
      }
      fingerprints.insert(parsed.fingerprint);
      min_header_timestamp =
          std::min(min_header_timestamp, parsed.header_timestamp_nsec);
      min_bag_timestamp = std::min(min_bag_timestamp, entry.timestamp_nsec);
      pending.push_back(PendingFrame{frame, &entry, std::move(parsed)});
    }

    if (pending.empty()) {
      error = "所选补拍帧均已存在于精选 bag，没有可追加的新图像";
      return false;
    }

    const uint64_t header_shift =
        min_header_timestamp <= max_header_timestamp
            ? max_header_timestamp + kMinimumFrameGapNsec - min_header_timestamp
            : 0;
    const uint64_t bag_shift =
        min_bag_timestamp <= max_bag_timestamp
            ? max_bag_timestamp + kMinimumFrameGapNsec - min_bag_timestamp
            : 0;
    uint64_t previous_header = max_header_timestamp;
    uint64_t previous_bag = max_bag_timestamp;
    rosbag2_cpp::Writer writer;
    rosbag2_storage::StorageOptions write_options;
    write_options.uri = temp_path.toStdString();
    write_options.storage_id = "sqlite3";
    writer.open(write_options, defaultConverter());
    for (const auto &topic : topics) writer.create_topic(topic);
    // A second streaming pass copies the original without retaining payloads.
    reader.open(read_options, defaultConverter());
    while (reader.has_next()) {
      index.checkCanceled();
      writer.write(reader.read_next());
    }
    reader.close();
    QJsonArray appended_frames;
    for (auto &frame : pending) {
      uint64_t adjusted_header =
          frame.parsed.header_timestamp_nsec + header_shift;
      if (adjusted_header <= previous_header)
        adjusted_header = previous_header + kMinimumFrameGapNsec;
      uint64_t adjusted_bag = frame.entry->timestamp_nsec + bag_shift;
      if (adjusted_bag <= previous_bag)
        adjusted_bag = previous_bag + kMinimumFrameGapNsec;

      ParsedImage adjusted;
      if (!parseImage(index.serializedFrame(frame.selected->frame_index), curated_type, true,
                      adjusted_header, adjusted, error)) {
        throw std::runtime_error(error);
      }
      writer.write(makeBagMessage(curated_topic, adjusted_bag, adjusted.serialized));
      previous_header = adjusted_header;
      previous_bag = adjusted_bag;

      QJsonObject item;
      item.insert("source_index",
                  static_cast<int>(frame.selected->frame_index));
      item.insert("source_timestamp_nsec",
                  QString::number(frame.entry->timestamp_nsec));
      item.insert("output_timestamp_nsec", QString::number(adjusted_header));
      item.insert("success", frame.selected->detection_success);
      appended_frames.append(item);
    }
    appended_count = static_cast<int>(pending.size());
    writer.close();

    QJsonObject root;
    QFile old_manifest(QString::fromStdString(curated_dir) +
                       "/selected_frames.json");
    if (old_manifest.open(QIODevice::ReadOnly)) {
      const QJsonDocument old_doc =
          QJsonDocument::fromJson(old_manifest.readAll());
      if (old_doc.isObject())
        root = old_doc.object();
    }
    QJsonArray batches = root.value("append_batches").toArray();
    QJsonObject batch;
    batch.insert("source_bag", QString::fromStdString(index.bagPath()));
    batch.insert("appended_count", appended_count);
    batch.insert("skipped_duplicates", skipped_duplicates);
    batch.insert("header_timestamp_shift_nsec", QString::number(header_shift));
    batch.insert("frames", appended_frames);
    batches.append(batch);
    root.insert("topic", QString::fromStdString(curated_topic));
    root.insert("message_type", QString::fromStdString(curated_type));
    root.insert("total_frames",
                static_cast<int>(existing_count + pending.size()));
    root.insert("previous_bag_backup", backup_path);
    root.insert("append_batches", batches);
    if (!writeJson(temp_path + "/selected_frames.json", root, error)) {
      QDir(temp_path).removeRecursively();
      return false;
    }

    index.checkCanceled();
    QDir parent(parent_path);
    if (!parent.rename(target_name, backup_name)) {
      QDir(temp_path).removeRecursively();
      error = "无法为原精选 bag 创建安全备份，请检查目录权限";
      return false;
    }
    if (!parent.rename(temp_name, target_name)) {
      const bool restored = parent.rename(backup_name, target_name);
      QDir(temp_path).removeRecursively();
      error = restored ? "合并 bag 替换失败，已恢复原精选 bag"
                       : "合并 bag 替换失败，原数据保存在: " + backup_path.toStdString();
      return false;
    }
    // Keep the pre-append bag recoverable; its exact path is in the manifest.

    manifest_path = curated_dir + "/selected_frames.json";
    return true;
  } catch (const std::exception &e) {
    if (QDir(temp_path).exists())
      QDir(temp_path).removeRecursively();
    error = e.what();
    return false;
  }
}

} // namespace kalibr_teaching_cpp
