#include "kalibr_teaching_cpp/KalibrJobRunner.hpp"

#include <QFileInfo>
#include <cstdlib>

namespace kalibr_teaching_cpp {

static QStringList prefixPathsFromEnv() {
  QStringList out;
  const char* keys[] = {"AMENT_PREFIX_PATH", "COLCON_PREFIX_PATH"};
  for (const char* key : keys) {
    const char* value = std::getenv(key);
    if (!value) continue;
    for (const QString& part : QString::fromLocal8Bit(value).split(':', Qt::SkipEmptyParts)) {
      if (!out.contains(part)) out.append(part);
    }
  }
  return out;
}

QString KalibrJobRunner::resolveExecutable(const QString& name) {
  for (const QString& prefix : prefixPathsFromEnv()) {
    const QString candidate = prefix + "/bin/" + name;
    if (QFileInfo::exists(candidate)) return candidate;
  }
  return name;
}

void KalibrJobRunner::applyChildEnvironment(QProcess& process) {
  QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
  env.insert("MPLBACKEND", "Agg");
  env.insert("QT_QPA_PLATFORM", "offscreen");
  env.remove("QT_PLUGIN_PATH");
  env.remove("QT_QPA_PLATFORM_PLUGIN_PATH");
  process.setProcessEnvironment(env);
  process.setProcessChannelMode(QProcess::MergedChannels);
}

}  // namespace kalibr_teaching_cpp
