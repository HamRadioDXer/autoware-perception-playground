#include "kalibr_teaching_cpp/ReviewWorker.hpp"
#include <QElapsedTimer>

namespace kalibr_teaching_cpp {
ReviewWorker::ReviewWorker(std::shared_ptr<std::atomic_bool> cancel)
    : inspector_(&detector_), cancel_(std::move(cancel)) {
  index_.setCancelCheck([this] { return cancel_->load(); });
}

void ReviewWorker::openSession(quint64 generation, const QString &path,
                               const QString &topic, const AprilGridConfig &target) {
  generation_ = generation;
  cache_.clear();
  QStringList topics;
  QString active, error;
  try {
  if (!index_.open(path.toStdString())) error = QString::fromStdString(index_.lastError());
  else {
    for (const auto &t : index_.imageTopics()) topics << QString::fromStdString(t.name);
    if (topics.isEmpty()) error = "这个 Bag 中没有 Image / CompressedImage 话题";
    else {
      active = topic.isEmpty() ? topics.first() : topic;
      if (!detector_.loadTarget(target)) error = QString::fromStdString(detector_.lastError());
      else if (!index_.loadTopic(active.toStdString())) error = QString::fromStdString(index_.lastError());
    }
  }
  } catch (const std::exception &e) { error = QString::fromUtf8(e.what()); }
  emit sessionReady(generation, topics, active, error.isEmpty() ? index_.frameCount() : 0, error);
}

void ReviewWorker::trimCache() {
  size_t bytes = 0;
  for (auto it = cache_.begin(); it != cache_.end();) {
    const auto &f = *it;
    const auto &overlay = f->inspection.overlay_bgr;
    bytes += f->gray.total() * f->gray.elemSize() + overlay.total() * overlay.elemSize();
    if (bytes > kCacheBudget) it = cache_.erase(it);
    else ++it;
  }
}

void ReviewWorker::requestFrame(quint64 generation, size_t index, bool detect) {
  auto result = std::make_shared<ReviewFrame>();
  result->generation = generation;
  result->index = index;
  try {
    index_.checkCanceled();
    if (generation != generation_) throw std::runtime_error("数据源已切换");
    for (auto it = cache_.begin(); it != cache_.end(); ++it) {
      if ((*it)->index == index) {
        *result = **it;
        result->decode_ms = 0;
        cache_.erase(it);
        break;
      }
    }
    if (result->gray.empty()) {
      QElapsedTimer timer;
      timer.start();
      result->timestamp_nsec = index_.frameAt(index).timestamp_nsec;
      result->gray = index_.decodeFrame(index);
      result->decode_ms = timer.elapsed();
      if (result->gray.empty()) throw std::runtime_error(index_.lastError());
    }
    if (detect && !result->inspected) {
      auto preview = std::make_shared<ReviewFrame>(*result);
      preview->complete = false;
      emit frameReady(preview);
      index_.checkCanceled();
      QElapsedTimer timer;
      timer.start();
      result->inspection = inspector_.inspect(result->gray, result->timestamp_nsec / 1e9);
      result->detect_ms = timer.elapsed();
      result->inspected = true;
    }
    cache_.push_front(result);
    trimCache();
  } catch (const std::exception &e) {
    result->error = QString::fromUtf8(e.what());
  }
  emit frameReady(result);
}

void ReviewWorker::exportSelection(const SelectedFramesModel &selection,
                                    const QString &output, bool append, const QString &topic) {
  FilteredBagExporter exporter;
  std::string manifest, error;
  int added = static_cast<int>(selection.count()), duplicates = 0;
  const bool ok = append
      ? exporter.appendToBag(index_, selection, output.toStdString(), topic.toStdString(),
                             added, duplicates, manifest, error)
      : exporter.exportBag(index_, selection, output.toStdString(), manifest, error);
  emit exportFinished(output, ok, added, duplicates,
                      QString::fromStdString(ok ? manifest : error));
}
}
