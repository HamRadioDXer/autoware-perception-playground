#pragma once

#include <QColor>
#include <QPointF>
#include <QVector>
#include <QWidget>

namespace kalibr_imucam_teaching_cpp {

struct LineSeries {
  QString label;
  QColor color;
  QVector<QPointF> points;
};

class PlotWidget : public QWidget {
  Q_OBJECT
 public:
  explicit PlotWidget(QWidget* parent = nullptr);

  void setTitle(const QString& title);
  void setAxisLabels(const QString& xLabel, const QString& yLabel);
  void setLines(const QVector<LineSeries>& lines);
  void setScatter(const QVector<QPointF>& points, const QVector<QColor>& colors = {});
  void setEqualAspect(bool enabled);

 protected:
  void paintEvent(QPaintEvent* event) override;

 private:
  struct Bounds {
    double xmin = -1.0;
    double xmax = 1.0;
    double ymin = -1.0;
    double ymax = 1.0;
  };

  Bounds computeBounds() const;
  QPointF mapPoint(const QPointF& p, const Bounds& b, const QRectF& area) const;
  QString formatTick(double value) const;

  QString title_;
  QString x_label_;
  QString y_label_;
  QVector<LineSeries> lines_;
  QVector<QPointF> scatter_;
  QVector<QColor> scatter_colors_;
  bool equal_aspect_ = false;
};

}  // namespace kalibr_imucam_teaching_cpp
