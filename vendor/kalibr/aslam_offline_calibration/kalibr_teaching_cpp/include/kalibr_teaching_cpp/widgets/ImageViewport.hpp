#pragma once
#include <QGraphicsView>
#include <QGraphicsPixmapItem>
#include <QWheelEvent>
#include <QPainter>

namespace kalibr_teaching_cpp {
class ImageViewport : public QGraphicsView {
public:
  explicit ImageViewport(QWidget *parent = nullptr) : QGraphicsView(parent) {
    setObjectName("imageViewport");
    setScene(new QGraphicsScene(this));
    item_ = scene()->addPixmap(QPixmap());
    setFrameShape(QFrame::NoFrame);
    setDragMode(QGraphicsView::ScrollHandDrag);
    setTransformationAnchor(QGraphicsView::AnchorUnderMouse);
    setRenderHint(QPainter::SmoothPixmapTransform);
    setMinimumSize(240, 140);
    setToolTip("滚轮缩放 · 拖动平移 · 双击适配窗口");
  }
  void setImage(const QImage &image) {
    const bool sizeChanged = item_->pixmap().size() != image.size();
    item_->setPixmap(QPixmap::fromImage(image));
    scene()->setSceneRect(item_->boundingRect());
    if (fit_ || sizeChanged) fitImage();
    viewport()->update();
  }
  void clearImage(const QString &message) {
    item_->setPixmap(QPixmap());
    message_ = message;
    viewport()->update();
  }
  void fitImage() {
    fit_ = true;
    if (!item_->pixmap().isNull()) fitInView(item_, Qt::KeepAspectRatio);
  }
  void actualSize() { fit_ = false; resetTransform(); }
protected:
  void resizeEvent(QResizeEvent *e) override { QGraphicsView::resizeEvent(e); if (fit_) fitImage(); }
  void wheelEvent(QWheelEvent *e) override {
    if (item_->pixmap().isNull()) return;
    const double factor = e->angleDelta().y() > 0 ? 1.2 : 1 / 1.2;
    if (transform().m11() * factor < .025 || transform().m11() * factor > 12) return;
    fit_ = false;
    scale(factor, factor);
    e->accept();
  }
  void mouseDoubleClickEvent(QMouseEvent *e) override { fitImage(); e->accept(); }
  void drawBackground(QPainter *p, const QRectF &r) override {
    p->fillRect(r, palette().color(QPalette::Base));
  }
  void drawForeground(QPainter *p, const QRectF &) override {
    if (!item_->pixmap().isNull()) return;
    p->save(); p->resetTransform();
    p->setPen(palette().color(QPalette::WindowText));
    QFont f = font(); f.setPixelSize(18); p->setFont(f);
    p->drawText(viewport()->rect().adjusted(24,24,-24,-24), Qt::AlignCenter | Qt::TextWordWrap, message_);
    p->restore();
  }
private:
  QGraphicsPixmapItem *item_ = nullptr;
  bool fit_ = true;
  QString message_ = "从一段清晰的采集开始\n\n打开 ROS2 Bag，选择图像话题后开始审帧\n覆盖画面边缘、远近距离与不同倾角";
};
}
