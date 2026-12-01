#include "kalibr_teaching_cpp/widgets/PlotCanvas.hpp"

#include <algorithm>
#include <cmath>
#include <QPainter>
#include <QPaintEvent>
#include <QSizePolicy>

namespace kalibr_teaching_cpp {

QColor jetColor(double t) {
  t = std::max(0.0, std::min(1.0, t));
  const double r = std::max(0.0, std::min(1.0, 1.5 - std::abs(4.0 * t - 3.0)));
  const double g = std::max(0.0, std::min(1.0, 1.5 - std::abs(4.0 * t - 2.0)));
  const double b = std::max(0.0, std::min(1.0, 1.5 - std::abs(4.0 * t - 1.0)));
  return QColor(static_cast<int>(r * 255), static_cast<int>(g * 255), static_cast<int>(b * 255));
}

PlotCanvas::PlotCanvas(QWidget* parent) : QWidget(parent) {
  setMinimumSize(160, 120);
  setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
  setAutoFillBackground(true);
}

void PlotCanvas::setTitle(const QString& title) {
  title_ = title;
  update();
}

void PlotCanvas::setXLabel(const QString& label) {
  x_label_ = label;
  update();
}

void PlotCanvas::setYLabel(const QString& label) {
  y_label_ = label;
  update();
}

void PlotCanvas::clear() {
  points_.clear();
  point_colors_.clear();
  hist_values_.clear();
  update();
}

void PlotCanvas::setScatterData(const QVector<QPointF>& points, const QVector<QColor>& colors) {
  mode_ = Mode::Scatter;
  points_ = points;
  point_colors_ = colors;
  if (point_colors_.size() != points_.size()) {
    point_colors_.resize(points_.size());
    for (int i = 0; i < points_.size(); ++i) point_colors_[i] = QColor(79, 157, 244, 200);
  }
  update();
}

void PlotCanvas::setLineData(const QVector<QPointF>& points, const QColor& color) {
  mode_ = Mode::Line;
  points_ = points;
  line_color_ = color;
  point_colors_.clear();
  update();
}

void PlotCanvas::setHistogramData(const QVector<double>& values, int bins) {
  mode_ = Mode::Histogram;
  hist_values_ = values;
  hist_bins_ = std::max(5, bins);
  points_.clear();
  point_colors_.clear();
  update();
}

PlotCanvas::Bounds PlotCanvas::computeBounds() const {
  Bounds b;
  if (mode_ == Mode::Histogram) {
    if (hist_values_.isEmpty()) return b;
    b.xmin = hist_values_.first();
    b.xmax = hist_values_.last();
    for (double v : hist_values_) {
      b.xmin = std::min(b.xmin, v);
      b.xmax = std::max(b.xmax, v);
    }
    const double vmin = b.xmin;
    const double vmax = b.xmax;
    const int bins = hist_bins_;
    QVector<int> counts(bins, 0);
    for (double v : hist_values_) {
      int idx = static_cast<int>((v - vmin) / (vmax - vmin + 1e-9) * bins);
      idx = std::max(0, std::min(bins - 1, idx));
      counts[idx]++;
    }
    int maxCount = 1;
    for (int c : counts) maxCount = std::max(maxCount, c);
    b.ymin = 0;
    b.ymax = maxCount * 1.1;
    return b;
  }
  if (points_.isEmpty()) return b;
  b.xmin = b.xmax = points_.first().x();
  b.ymin = b.ymax = points_.first().y();
  for (const QPointF& p : points_) {
    b.xmin = std::min(b.xmin, static_cast<double>(p.x()));
    b.xmax = std::max(b.xmax, static_cast<double>(p.x()));
    b.ymin = std::min(b.ymin, static_cast<double>(p.y()));
    b.ymax = std::max(b.ymax, static_cast<double>(p.y()));
  }
  const double dx = (b.xmax - b.xmin) * 0.05 + 1e-6;
  const double dy = (b.ymax - b.ymin) * 0.05 + 1e-6;
  b.xmin -= dx;
  b.xmax += dx;
  b.ymin -= dy;
  b.ymax += dy;
  return b;
}

QPointF PlotCanvas::mapToWidget(const QPointF& p, const Bounds& b, const QRect& plotArea) const {
  const double nx = (p.x() - b.xmin) / (b.xmax - b.xmin);
  double ny = (p.y() - b.ymin) / (b.ymax - b.ymin);
  if (invert_y_) ny = 1.0 - ny;
  return QPointF(plotArea.left() + nx * plotArea.width(), plotArea.top() + (1.0 - ny) * plotArea.height());
}

QString PlotCanvas::formatTickValue(double v) const {
  const double av = std::abs(v);
  if (av >= 1000.0) return QString::number(v, 'f', 0);
  if (av >= 100.0) return QString::number(v, 'f', 1);
  if (av >= 10.0) return QString::number(v, 'f', 1);
  if (av >= 1.0) return QString::number(v, 'f', 2);
  if (av >= 0.01) return QString::number(v, 'f', 3);
  return QString::number(v, 'g', 2);
}

void PlotCanvas::drawAxisTicks(QPainter& g, const QRect& plotArea, const Bounds& b,
                               int marginLeftTicks) const {
  QFont tickFont = g.font();
  tickFont.setPixelSize(12);
  g.setFont(tickFont);
  g.setPen(palette().color(QPalette::WindowText));

  const int numTicks = 5;
  for (int i = 0; i <= numTicks; ++i) {
    const double t = static_cast<double>(i) / numTicks;
    const double xv = b.xmin + t * (b.xmax - b.xmin);
    const QPointF pw = mapToWidget(QPointF(xv, b.ymin), b, plotArea);
    g.drawLine(QPointF(pw.x(), plotArea.bottom()), QPointF(pw.x(), plotArea.bottom() + 4));
    const QString label = formatTickValue(xv);
    const QRect textRect(static_cast<int>(pw.x()) - 30, plotArea.bottom() + 5, 60, 14);
    g.drawText(textRect, Qt::AlignHCenter | Qt::AlignTop, label);
  }

  for (int i = 0; i <= numTicks; ++i) {
    const double t = static_cast<double>(i) / numTicks;
    const double yv = b.ymin + t * (b.ymax - b.ymin);
    const QPointF pw = mapToWidget(QPointF(b.xmin, yv), b, plotArea);
    g.drawLine(QPointF(plotArea.left() - 4, pw.y()), QPointF(plotArea.left(), pw.y()));
    const QString label = formatTickValue(yv);
    const QRect textRect(plotArea.left() - marginLeftTicks, static_cast<int>(pw.y()) - 7,
                         marginLeftTicks - 6, 14);
    g.drawText(textRect, Qt::AlignRight | Qt::AlignVCenter, label);
  }
}

void PlotCanvas::drawColorbar(QPainter& g, const QRect& plotArea) const {
  if (!show_colorbar_hint_ || max_color_index_ <= 0) return;

  const QRect cb(plotArea.right() + 10, plotArea.top(), 14, plotArea.height());
  for (int y = 0; y < cb.height(); ++y) {
    const double t = 1.0 - static_cast<double>(y) / cb.height();
    g.setPen(jetColor(t));
    g.drawLine(cb.left(), cb.top() + y, cb.right(), cb.top() + y);
  }
  g.setPen(palette().color(QPalette::WindowText));
  g.drawRect(cb);

  QFont tickFont = g.font();
  tickFont.setPixelSize(12);
  g.setFont(tickFont);

  const int labelW = 36;
  const int x = cb.right() + 4;
  g.drawText(QRect(x, plotArea.top() - 2, labelW, 14), Qt::AlignLeft | Qt::AlignTop,
             QString::number(max_color_index_));
  g.drawText(QRect(x, plotArea.bottom() - 12, labelW, 14), Qt::AlignLeft | Qt::AlignBottom, "0");
  g.drawText(QRect(cb.left() - 2, plotArea.top() - 16, cb.width() + labelW + 8, 14),
             Qt::AlignHCenter | Qt::AlignTop, colorbar_label_);
}

void PlotCanvas::paintEvent(QPaintEvent*) {
  QPainter g(this);
  g.setRenderHint(QPainter::Antialiasing, true);

  const int marginLeftTicks = 46;
  const int marginLeftLabel = 30;
  const int marginL = marginLeftTicks + marginLeftLabel;
  const int marginBottomTicks = 20;
  const int marginBottomLabel = 22;
  const int marginB = marginBottomTicks + marginBottomLabel;
  const int marginT = title_.isEmpty() ? 6 : 24;
  const int marginR = show_colorbar_hint_ ? 76 : 10;
  QRect plotArea(marginL, marginT, width() - marginL - marginR, height() - marginT - marginB);
  if (plotArea.width() < 20 || plotArea.height() < 20) return;

  g.fillRect(rect(), palette().color(QPalette::Window));

  if (!title_.isEmpty()) {
    g.setPen(palette().color(QPalette::WindowText));
    QFont titleFont = g.font();
    titleFont.setPixelSize(12);
    titleFont.setBold(true);
    g.setFont(titleFont);
    g.drawText(QRect(marginL, 2, plotArea.width(), marginT - 2), Qt::AlignLeft | Qt::AlignVCenter,
               title_);
  }

  Bounds b = computeBounds();

  if (equal_aspect_ && mode_ != Mode::Histogram) {
    const double dataW = b.xmax - b.xmin;
    const double dataH = b.ymax - b.ymin;
    const double aspect = static_cast<double>(plotArea.width()) / plotArea.height();
    const double dataAspect = dataW / dataH;
    if (dataAspect > aspect) {
      const double center = (b.ymin + b.ymax) / 2.0;
      const double half = dataW / aspect / 2.0;
      b.ymin = center - half;
      b.ymax = center + half;
    } else {
      const double center = (b.xmin + b.xmax) / 2.0;
      const double half = dataH * aspect / 2.0;
      b.xmin = center - half;
      b.xmax = center + half;
    }
  }

  g.setPen(palette().color(QPalette::Mid));
  g.drawRect(plotArea);
  for (int i = 1; i < 5; ++i) {
    const int x = plotArea.left() + plotArea.width() * i / 5;
    const int y = plotArea.top() + plotArea.height() * i / 5;
    g.drawLine(x, plotArea.top(), x, plotArea.bottom());
    g.drawLine(plotArea.left(), y, plotArea.right(), y);
  }

  g.setPen(palette().color(QPalette::WindowText));
  g.drawText(QRect(marginL, height() - marginBottomLabel + 2, plotArea.width(), marginBottomLabel - 2),
             Qt::AlignHCenter | Qt::AlignVCenter, x_label_);
  g.save();
  g.translate(marginLeftLabel / 2, height() / 2);
  g.rotate(-90);
  g.drawText(QRect(-height() / 2, -10, height(), 20), Qt::AlignCenter, y_label_);
  g.restore();

  drawAxisTicks(g, plotArea, b, marginLeftTicks);

  if (mode_ == Mode::Histogram && !hist_values_.isEmpty()) {
  const double vmin = b.xmin;
  const double vmax = b.xmax;
  const int bins = hist_bins_;
  QVector<int> counts(bins, 0);
  for (double v : hist_values_) {
    int idx = static_cast<int>((v - vmin) / (vmax - vmin + 1e-9) * bins);
    idx = std::max(0, std::min(bins - 1, idx));
    counts[idx]++;
  }
  // bounds already include ymax from computeBounds()

  g.setBrush(QColor(79, 157, 244, 180));
  g.setPen(Qt::NoPen);
  for (int i = 0; i < bins; ++i) {
    const double x0 = vmin + (vmax - vmin) * i / bins;
    const double x1 = vmin + (vmax - vmin) * (i + 1) / bins;
    QPointF p0 = mapToWidget(QPointF(x0, 0), b, plotArea);
    QPointF p1 = mapToWidget(QPointF(x1, counts[i]), b, plotArea);
    QRectF bar(QPointF(p0.x(), p1.y()), QPointF(p1.x(), p0.y()));
    g.drawRect(bar);
  }
  } else if (mode_ == Mode::Line && points_.size() >= 2) {
    g.setPen(QPen(line_color_.isValid() ? line_color_ : QColor(79, 157, 244), 1.5));
    for (int i = 1; i < points_.size(); ++i) {
      g.drawLine(mapToWidget(points_[i - 1], b, plotArea), mapToWidget(points_[i], b, plotArea));
    }
    g.setPen(QPen(line_color_, 1));
    for (const QPointF& p : points_) {
      g.drawPoint(mapToWidget(p, b, plotArea));
    }
  } else if (mode_ == Mode::Scatter && !points_.isEmpty()) {
    for (int i = 0; i < points_.size(); ++i) {
      g.setPen(point_colors_.at(i));
      g.drawLine(mapToWidget(points_[i], b, plotArea), mapToWidget(points_[i], b, plotArea));
      g.drawEllipse(mapToWidget(points_[i], b, plotArea), 2, 2);
    }
  }

  if (show_colorbar_hint_ && max_color_index_ > 0) {
    drawColorbar(g, plotArea);
  }
}

}  // namespace kalibr_teaching_cpp
