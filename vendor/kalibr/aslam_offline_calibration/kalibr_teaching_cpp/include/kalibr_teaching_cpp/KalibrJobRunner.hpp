#pragma once

#include <QProcess>
#include <QString>

namespace kalibr_teaching_cpp {

/** Resolve kalibr CLI tools and configure child-process environment. */
class KalibrJobRunner {
 public:
  static QString resolveExecutable(const QString& name);
  static void applyChildEnvironment(QProcess& process);
};

}  // namespace kalibr_teaching_cpp
