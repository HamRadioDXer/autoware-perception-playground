#include "kalibr_imucam_teaching_cpp/MainWindow.hpp"

#include <QApplication>
#include <QCoreApplication>

int main(int argc, char** argv) {
  QApplication app(argc, argv);
  QCoreApplication::setApplicationName("kalibr_imucam_teaching_cpp");
  kalibr_imucam_teaching_cpp::MainWindow win;
  win.show();
  return app.exec();
}
