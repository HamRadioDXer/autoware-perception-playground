#include "kalibr_teaching_cpp/MainWindow.hpp"
#include "kalibr_teaching_cpp/TeachingWindow.hpp"

#include <QApplication>
#include <QCoreApplication>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <unistd.h>

int main(int argc, char** argv) {
  QCoreApplication::setAttribute(Qt::AA_EnableHighDpiScaling);
  QCoreApplication::setAttribute(Qt::AA_UseHighDpiPixmaps);
  QCoreApplication::setOrganizationName("kalibr");
  QCoreApplication::setApplicationName("kalibr_teaching_cpp");
  QApplication app(argc, argv);
  if (app.arguments().contains("--teaching")) {
    auto *teaching = new kalibr_teaching_cpp::TeachingWindow;
    if (app.arguments().contains("--platform-handoff-stdin")) {
      QFile input;
      QByteArray bytes;
      if (input.open(STDIN_FILENO, QIODevice::ReadOnly, QFileDevice::AutoCloseHandle)) bytes = input.read(8193);
      input.close();
      const auto handoff = bytes.size() <= 8192 ? QJsonDocument::fromJson(bytes).object() : QJsonObject{};
      bytes.fill('\0'); bytes.clear();
      teaching->loginFromPlatform(handoff.value("api_url").toString(), handoff.value("ticket").toString(), handoff.value("session_id").toInt());
    }
    teaching->show();
    return app.exec();
  }
  kalibr_teaching_cpp::MainWindow win;
  win.show();
  return app.exec();
}
