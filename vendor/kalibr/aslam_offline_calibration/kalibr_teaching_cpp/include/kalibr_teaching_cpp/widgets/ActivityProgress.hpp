#pragma once
#include <QElapsedTimer>
#include <QPainter>
#include <QTimer>
#include <QWidget>

namespace kalibr_teaching_cpp {
// Unknown-duration task activity, not a fabricated completion percentage.
// The track always occupies three logical pixels; only its paint state changes.
class ActivityProgress : public QWidget {
public:
  explicit ActivityProgress(QWidget *parent = nullptr) : QWidget(parent) {
    setObjectName("taskProgress");
    setFixedHeight(3);
    setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
    setAccessibleName("后台任务进度指示");
    setAccessibleDescription("单向流动表示正在处理，不代表完成百分比");
    setToolTip("后台任务处理中 · 具体阶段见底部状态文字，不表示完成百分比");
    timer_.setInterval(33);
    connect(&timer_, &QTimer::timeout, this, [this]{ update(); });
  }
  bool isActive() const { return active_; }
  void setActive(bool active) {
    if (active_ == active) return;
    active_ = active;
    if (active_) { elapsed_.start(); if (isVisible()) timer_.start(); }
    else timer_.stop();
    update();
  }
protected:
  void showEvent(QShowEvent *event) override {
    QWidget::showEvent(event);
    if (active_) timer_.start();
  }
  void hideEvent(QHideEvent *event) override {
    timer_.stop(); QWidget::hideEvent(event);
  }
  void paintEvent(QPaintEvent *) override {
    QPainter painter(this);
    painter.fillRect(rect(), palette().color(QPalette::Window));
    QColor track=palette().color(QPalette::Mid); track.setAlpha(64);
    painter.fillRect(rect(), track);
    if (!active_ || width()<=0) return;
    // Wrap in one direction; never bounce or restart between playback frames.
    const qreal x=(elapsed_.elapsed()%1800)/1800.0*width();
    const qreal segment=width()*.22;
    const QColor accent=palette().color(QPalette::Highlight);
    painter.fillRect(QRectF(x,0,segment,height()),accent);
    painter.fillRect(QRectF(x-width(),0,segment,height()),accent);
  }
private:
  QTimer timer_;
  QElapsedTimer elapsed_;
  bool active_=false;
};
}
