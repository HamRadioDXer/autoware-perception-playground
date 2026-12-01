#pragma once

#include "kalibr_teaching_cpp/FrameInspector.hpp"
#include "kalibr_teaching_cpp/RosbagIndex.hpp"
#include "kalibr_teaching_cpp/FilteredBagExporter.hpp"
#include <QObject>
#include <QStringList>
#include <atomic>
#include <list>
#include <memory>

namespace kalibr_teaching_cpp {

struct ReviewFrame {
  quint64 generation = 0;
  size_t index = 0;
  uint64_t timestamp_nsec = 0;
  cv::Mat gray;
  InspectionResult inspection;
  bool inspected = false;
  bool complete = true;
  QString error;
  qint64 decode_ms = 0;
  qint64 detect_ms = 0;
};
using ReviewFramePtr = std::shared_ptr<ReviewFrame>;

// Every bag, detector and cache access is confined to this worker's thread.
class ReviewWorker : public QObject {
  Q_OBJECT
public:
  explicit ReviewWorker(std::shared_ptr<std::atomic_bool> cancel);
  void openSession(quint64 generation, const QString &path, const QString &topic,
                   const AprilGridConfig &target);
  void requestFrame(quint64 generation, size_t index, bool detect);
  void exportSelection(const SelectedFramesModel &selection, const QString &output,
                       bool append, const QString &topic);
  static constexpr size_t kCacheBudget = 256u * 1024u * 1024u;
signals:
  void sessionReady(quint64 generation, const QStringList &topics, const QString &active,
                    quint64 count, const QString &error);
  void frameReady(kalibr_teaching_cpp::ReviewFramePtr frame);
  void exportFinished(const QString &output, bool success, int added, int duplicates,
                      const QString &message);
private:
  void trimCache();
  RosbagIndex index_;
  TargetDetector detector_;
  FrameInspector inspector_;
  std::shared_ptr<std::atomic_bool> cancel_;
  quint64 generation_ = 0;
  std::list<ReviewFramePtr> cache_;
};
}
Q_DECLARE_METATYPE(kalibr_teaching_cpp::ReviewFramePtr)
