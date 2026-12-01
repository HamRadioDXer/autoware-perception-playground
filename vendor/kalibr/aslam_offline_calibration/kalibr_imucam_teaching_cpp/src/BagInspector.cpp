#include "kalibr_imucam_teaching_cpp/BagInspector.hpp"

#include <QFile>
#include <QMap>
#include <QRegularExpression>
#include <QSet>
#include <rosbag2_cpp/reader.hpp>
#include <rosbag2_storage/storage_options.hpp>

namespace kalibr_imucam_teaching_cpp {

namespace {

rosbag2_cpp::ConverterOptions defaultConverter() {
  rosbag2_cpp::ConverterOptions opts;
  opts.input_serialization_format = "cdr";
  opts.output_serialization_format = "cdr";
  return opts;
}

}  // namespace

QStringList BagInspector::readRosTopicsFromYaml(const QString& path) {
  QFile file(path);
  QStringList topics;
  if (!file.open(QIODevice::ReadOnly)) return topics;
  const QString text = QString::fromUtf8(file.readAll());
  const QRegularExpression re("^\\s*rostopic\\s*:\\s*['\"]?([^'\"\\s#]+)",
                              QRegularExpression::MultilineOption);
  QRegularExpressionMatchIterator it = re.globalMatch(text);
  while (it.hasNext()) {
    const QString topic = it.next().captured(1).trimmed();
    if (!topic.isEmpty() && !topics.contains(topic)) topics.append(topic);
  }
  return topics;
}

BagInspection BagInspector::inspect(const QString& bagPath, const QStringList& requestedTopics) {
  BagInspection result;
  QSet<QString> requested;
  for (const QString& topic : requestedTopics) {
    if (!topic.trimmed().isEmpty()) requested.insert(topic.trimmed());
  }

  try {
    rosbag2_cpp::Reader reader;
    rosbag2_storage::StorageOptions storage_options;
    storage_options.uri = bagPath.toStdString();
    storage_options.storage_id = "sqlite3";
    reader.open(storage_options, defaultConverter());

    QMap<QString, TopicStats> stats;
    for (const auto& meta : reader.get_all_topics_and_types()) {
      const QString name = QString::fromStdString(meta.name);
      TopicStats st;
      st.name = name;
      st.type = QString::fromStdString(meta.type);
      st.exists = true;
      stats.insert(name, st);
      result.all_topics.append(name + "  [" + st.type + "]");
    }

    while (reader.has_next()) {
      auto msg = reader.read_next();
      const QString topic = QString::fromStdString(msg->topic_name);
      if (!requested.contains(topic)) continue;
      TopicStats& st = stats[topic];
      st.name = topic;
      st.exists = true;
      const double t = static_cast<double>(msg->time_stamp) * 1e-9;
      if (st.count == 0) st.start_sec = t;
      st.end_sec = t;
      ++st.count;
    }
    reader.close();

    for (const QString& topic : requestedTopics) {
      TopicStats st;
      if (stats.contains(topic)) st = stats.value(topic);
      else st.name = topic;
      result.requested_topics.push_back(st);
    }

    result.ok = true;
    return result;
  } catch (const std::exception& e) {
    result.ok = false;
    result.error = QString::fromStdString(e.what());
    return result;
  }
}

}  // namespace kalibr_imucam_teaching_cpp
