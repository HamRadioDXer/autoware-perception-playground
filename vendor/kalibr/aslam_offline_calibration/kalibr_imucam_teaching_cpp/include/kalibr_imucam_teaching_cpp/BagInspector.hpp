#pragma once

#include <QString>
#include <QStringList>
#include <QVector>

namespace kalibr_imucam_teaching_cpp {

struct TopicStats {
  QString name;
  QString type;
  int count = 0;
  double start_sec = 0.0;
  double end_sec = 0.0;
  bool exists = false;

  double duration() const { return end_sec > start_sec ? end_sec - start_sec : 0.0; }
  double frequency() const { return duration() > 0.0 ? static_cast<double>(count - 1) / duration() : 0.0; }
};

struct BagInspection {
  bool ok = false;
  QString error;
  QVector<TopicStats> requested_topics;
  QStringList all_topics;
};

class BagInspector {
 public:
  static QStringList readRosTopicsFromYaml(const QString& path);
  static BagInspection inspect(const QString& bagPath, const QStringList& requestedTopics);
};

}  // namespace kalibr_imucam_teaching_cpp
