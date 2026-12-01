#pragma once

#include <QColor>
#include <QPointF>
#include <QString>
#include <QVector>
#include <QWidget>

namespace kalibr_teaching_cpp {

/** Matplotlib-style jet colormap, t in [0,1]. */
QColor jetColor(double t);

class PlotCanvas : public QWidget {
  Q_OBJECT
 public:
  enum class Mode { Scatter, Line, Histogram };

  explicit PlotCanvas(QWidget* parent = nullptr);

  void setTitle(const QString& title);
  void setXLabel(const QString& label);
  void setYLabel(const QString& label);
  void clear();

  void setScatterData(const QVector<QPointF>& points, const QVector<QColor>& colors);
  void setLineData(const QVector<QPointF>& points, const QColor& color = QColor(0, 0, 255));
  void setHistogramData(const QVector<double>& values, int bins = 30);

  void setEqualAspect(bool on) { equal_aspect_ = on; update(); }
  void setInvertY(bool on) { invert_y_ = on; update(); }
  void setShowColorbarHint(bool on) { show_colorbar_hint_ = on; update(); }
  void setColorbarLabel(const QString& label) { colorbar_label_ = label; update(); }
  void setMaxColorIndex(int n) { max_color_index_ = n; update(); }

 protected:
  void paintEvent(QPaintEvent* event) override;

 private:
  struct Bounds {
    double xmin = 0, xmax = 1, ymin = 0, ymax = 1;
  };
  Bounds computeBounds() const;
  QPointF mapToWidget(const QPointF& p, const Bounds& b, const QRect& plotArea) const;
  QString formatTickValue(double v) const;
  void drawAxisTicks(QPainter& g, const QRect& plotArea, const Bounds& b, int marginLeftTicks) const;
  void drawColorbar(QPainter& g, const QRect& plotArea) const;

  Mode mode_ = Mode::Scatter;
  QString title_;
  QString x_label_;
  QString y_label_;
  QString colorbar_label_;
  QVector<QPointF> points_;
  QVector<QColor> point_colors_;
  QColor line_color_;
  QVector<double> hist_values_;
  int hist_bins_ = 30;
  bool equal_aspect_ = false;
  bool invert_y_ = false;
  bool show_colorbar_hint_ = false;
  int max_color_index_ = 1;
};

}  // namespace kalibr_teaching_cpp
