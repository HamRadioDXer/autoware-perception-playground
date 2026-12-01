#include "kalibr_imucam_teaching_cpp/PlotWidget.hpp"

#include <QPainter>
#include <QPaintEvent>
#include <QSizePolicy>
#include <algorithm>
#include <cmath>

namespace kalibr_imucam_teaching_cpp {

PlotWidget::PlotWidget(QWidget* parent) : QWidget(parent) {
  setMinimumSize(260, 180);
  setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
  setFixedHeight(230);
  setAutoFillBackground(true);
}

void PlotWidget::setTitle(const QString& title) {
  title_ = title;
  update();
}

void PlotWidget::setAxisLabels(const QString& xLabel, const QString& yLabel) {
  x_label_ = xLabel;
  y_label_ = yLabel;
  update();
}

void PlotWidget::setLines(const QVector<LineSeries>& lines) {
  lines_ = lines;
  scatter_.clear();
  scatter_colors_.clear();
  update();
}

void PlotWidget::setScatter(const QVector<QPointF>& points, const QVector<QColor>& colors) {
  scatter_ = points;
  scatter_colors_ = colors;
  lines_.clear();
  update();
}

void PlotWidget::setEqualAspect(bool enabled) {
  equal_aspect_ = enabled;
  update();
}

PlotWidget::Bounds PlotWidget::computeBounds() const {
  Bounds b;
  bool has = false;
  auto expand = [&](const QPointF& p) {
    if (!std::isfinite(p.x()) || !std::isfinite(p.y())) return;
    if (!has) {
      b.xmin = b.xmax = p.x();
      b.ymin = b.ymax = p.y();
      has = true;
      return;
    }
    b.xmin = std::min(b.xmin, static_cast<double>(p.x()));
    b.xmax = std::max(b.xmax, static_cast<double>(p.x()));
    b.ymin = std::min(b.ymin, static_cast<double>(p.y()));
    b.ymax = std::max(b.ymax, static_cast<double>(p.y()));
  };

  for (const LineSeries& series : lines_) {
    for (const QPointF& p : series.points) expand(p);
  }
  for (const QPointF& p : scatter_) expand(p);
  if (!has) return b;

  double dx = (b.xmax - b.xmin) * 0.06 + 1e-9;
  double dy = (b.ymax - b.ymin) * 0.08 + 1e-9;
  if (std::abs(b.xmax - b.xmin) < 1e-9) dx = 1.0;
  if (std::abs(b.ymax - b.ymin) < 1e-9) dy = 1.0;
  b.xmin -= dx;
  b.xmax += dx;
  b.ymin -= dy;
  b.ymax += dy;
  return b;
}

QPointF PlotWidget::mapPoint(const QPointF& p, const Bounds& b, const QRectF& area) const {
  const double nx = (p.x() - b.xmin) / (b.xmax - b.xmin);
  const double ny = (p.y() - b.ymin) / (b.ymax - b.ymin);
  return QPointF(area.left() + nx * area.width(), area.bottom() - ny * area.height());
}

QString PlotWidget::formatTick(double value) const {
  const double av = std::abs(value);
  if (av >= 1000.0) return QString::number(value, 'f', 0);
  if (av >= 10.0) return QString::number(value, 'f', 1);
  if (av >= 1.0) return QString::number(value, 'f', 2);
  if (av >= 0.01) return QString::number(value, 'f', 3);
  return QString::number(value, 'g', 2);
}

void PlotWidget::paintEvent(QPaintEvent*) {
  QPainter g(this);
  g.setRenderHint(QPainter::Antialiasing, true);
  g.fillRect(rect(), QColor(252, 252, 252));

  const int left = 58;
  const int right = 16;
  const int top = title_.isEmpty() ? 10 : 28;
  const int bottom = 42;
  QRectF area(left, top, std::max(20, width() - left - right),
              std::max(20, height() - top - bottom));

  Bounds b = computeBounds();
  if (equal_aspect_) {
    const double dataW = b.xmax - b.xmin;
    const double dataH = b.ymax - b.ymin;
    const double aspect = area.width() / area.height();
    if (dataW / dataH > aspect) {
      const double c = (b.ymin + b.ymax) * 0.5;
      const double half = dataW / aspect * 0.5;
      b.ymin = c - half;
      b.ymax = c + half;
    } else {
      const double c = (b.xmin + b.xmax) * 0.5;
      const double half = dataH * aspect * 0.5;
      b.xmin = c - half;
      b.xmax = c + half;
    }
  }

  if (!title_.isEmpty()) {
    QFont f = g.font();
    f.setBold(true);
    f.setPointSize(9);
    g.setFont(f);
    g.setPen(QColor(40, 40, 40));
    g.drawText(QRectF(left, 2, area.width(), 22), Qt::AlignLeft | Qt::AlignVCenter, title_);
  }

  g.setPen(QColor(205, 205, 205));
  g.drawRect(area);
  for (int i = 1; i < 5; ++i) {
    const double x = area.left() + area.width() * i / 5.0;
    const double y = area.top() + area.height() * i / 5.0;
    g.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()));
    g.drawLine(QPointF(area.left(), y), QPointF(area.right(), y));
  }

  QFont tickFont = g.font();
  tickFont.setBold(false);
  tickFont.setPointSize(8);
  g.setFont(tickFont);
  g.setPen(QColor(80, 80, 80));
  for (int i = 0; i <= 5; ++i) {
    const double t = i / 5.0;
    const double xv = b.xmin + t * (b.xmax - b.xmin);
    const double yv = b.ymin + t * (b.ymax - b.ymin);
    const double x = area.left() + t * area.width();
    const double y = area.bottom() - t * area.height();
    g.drawText(QRectF(x - 30, area.bottom() + 4, 60, 14), Qt::AlignHCenter, formatTick(xv));
    g.drawText(QRectF(2, y - 7, left - 8, 14), Qt::AlignRight | Qt::AlignVCenter,
               formatTick(yv));
  }
  g.drawText(QRectF(left, height() - 24, area.width(), 18), Qt::AlignHCenter, x_label_);
  g.save();
  g.translate(14, area.center().y());
  g.rotate(-90);
  g.drawText(QRectF(-area.height() / 2.0, -10, area.height(), 18), Qt::AlignCenter, y_label_);
  g.restore();

  for (const LineSeries& series : lines_) {
    if (series.points.size() < 2) continue;
    g.setPen(QPen(series.color, 1.3));
    QPointF prev = mapPoint(series.points[0], b, area);
    for (int i = 1; i < series.points.size(); ++i) {
      const QPointF p = mapPoint(series.points[i], b, area);
      g.drawLine(prev, p);
      prev = p;
    }
  }

  for (int i = 0; i < scatter_.size(); ++i) {
    QColor c = i < scatter_colors_.size() ? scatter_colors_[i] : QColor(30, 80, 220, 170);
    g.setPen(c);
    g.setBrush(c);
    g.drawEllipse(mapPoint(scatter_[i], b, area), 2.0, 2.0);
  }

  if (!lines_.isEmpty()) {
    int x = left + 6;
    int y = top + 6;
    QFont f = g.font();
    f.setPointSize(8);
    g.setFont(f);
    for (const LineSeries& series : lines_) {
      if (series.label.isEmpty()) continue;
      g.setPen(QPen(series.color, 2));
      g.drawLine(x, y + 6, x + 16, y + 6);
      g.setPen(QColor(60, 60, 60));
      g.drawText(QRectF(x + 20, y, 120, 14), Qt::AlignLeft | Qt::AlignVCenter, series.label);
      y += 14;
      if (y > area.bottom() - 14) break;
    }
  }
}

}  // namespace kalibr_imucam_teaching_cpp
