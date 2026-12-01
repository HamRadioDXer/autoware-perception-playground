#include "kalibr_teaching_cpp/FastCalibYamlExporter.hpp"

#include <QFile>
#include <QLocale>
#include <QRegularExpression>
#include <QSaveFile>
#include <QTextStream>
#include <QVector>
#include <cmath>

namespace kalibr_teaching_cpp {
namespace {

bool extractCam0Block(const QString &text, QString &block, QString &error) {
  const QRegularExpression cam0Re(
      QStringLiteral("(?m)^cam0\\s*:\\s*$"));
  const QRegularExpressionMatch match = cam0Re.match(text);
  if (!match.hasMatch()) {
    error = "camchain 中未找到 cam0";
    return false;
  }

  const int begin = match.capturedEnd();
  const QRegularExpression nextCamRe(
      QStringLiteral("(?m)^cam\\d+\\s*:\\s*$"));
  const QRegularExpressionMatch next = nextCamRe.match(text, begin);
  const int end = next.hasMatch() ? next.capturedStart() : text.size();
  block = text.mid(begin, end - begin);
  return true;
}

bool extractArray(const QString &block, const QString &key, QVector<QString> &out,
                  QString &error) {
  const QRegularExpression re(
      QStringLiteral("(?ms)^\\s*%1\\s*:\\s*\\[([^\\]]+)\\]")
          .arg(QRegularExpression::escape(key)));
  const QRegularExpressionMatch match = re.match(block);
  if (!match.hasMatch()) {
    error = "cam0 缺少字段: " + key;
    return false;
  }

  out.clear();
  const QStringList parts = match.captured(1).split(',');
  const QLocale locale = QLocale::c();
  for (const QString &raw : parts) {
    const QString token = raw.trimmed();
    if (token.isEmpty()) {
      continue;
    }
    bool ok = false;
    const double number = locale.toDouble(token, &ok);
    if (!ok || !std::isfinite(number)) {
      error = "cam0 字段 " + key + " 中包含无法解析的数字: " + token;
      return false;
    }
    out.push_back(token);
  }
  return true;
}

bool writeFastCalibYaml(const QString &path, const QVector<QString> &intr,
                        const QVector<QString> &dist, QString &error) {
  QSaveFile file(path);
  if (!file.open(QIODevice::WriteOnly | QIODevice::Text)) {
    error = "无法写入 FAST-Calib2 YAML: " + path + "\n" + file.errorString();
    return false;
  }

  QTextStream s(&file);
  s.setCodec("UTF-8");
  s << "# Camera intrinsics for FAST-Calib2 GUI \"Import Camera YAML\".\n";
  s << "# Format: direct qr_params-style keys consumed by "
       "scripts/fast_calib_gui.py.\n\n";
  s << "fx: " << intr.at(0) << "\n";
  s << "fy: " << intr.at(1) << "\n";
  s << "cx: " << intr.at(2) << "\n";
  s << "cy: " << intr.at(3) << "\n";
  s << "k1: " << dist.at(0) << "\n";
  s << "k2: " << dist.at(1) << "\n";
  s << "p1: " << dist.at(2) << "\n";
  s << "p2: " << dist.at(3) << "\n";

  if (!file.commit()) {
    error = "保存 FAST-Calib2 YAML 失败: " + path + "\n" + file.errorString();
    return false;
  }
  return true;
}

} // namespace

bool FastCalibYamlExporter::exportFromCamchain(const QString &camchainPath,
                                               const QString &outputPath,
                                               QString &error) {
  QFile input(camchainPath);
  if (!input.open(QIODevice::ReadOnly | QIODevice::Text)) {
    error = "无法打开 camchain: " + camchainPath + "\n" + input.errorString();
    return false;
  }

  QString block;
  if (!extractCam0Block(QString::fromUtf8(input.readAll()), block, error)) {
    return false;
  }

  QVector<QString> intrinsics;
  const auto field = [&block](const QString &name) {
    return QRegularExpression("(?m)^[ \\t]*" + name + ":[ \\t]*['\"]?([^'\"\\s#]+)")
        .match(block).captured(1);
  };
  if (field("camera_model") != "pinhole" || field("distortion_model") != "radtan") {
    error = "FAST-Calib2 相机 YAML 仅支持 pinhole + radtan；当前模型不兼容，原始 camchain 保持不变";
    return false;
  }
  QVector<QString> distortion;
  if (!extractArray(block, QStringLiteral("intrinsics"), intrinsics, error)) {
    return false;
  }
  if (!extractArray(block, QStringLiteral("distortion_coeffs"), distortion,
                    error)) {
    return false;
  }

  if (intrinsics.size() != 4) {
    error = QString("FAST-Calib2 导出只支持 pinhole 内参 [fx, fy, cx, cy]，"
                    "当前 cam0 intrinsics 数量为 %1")
                .arg(intrinsics.size());
    return false;
  }
  if (distortion.size() != 4) {
    error = QString("FAST-Calib2 导出需要 radtan 畸变 [k1, k2, p1, p2]，"
                    "当前 cam0 distortion_coeffs 数量为 %1")
                .arg(distortion.size());
    return false;
  }

  return writeFastCalibYaml(outputPath, intrinsics, distortion, error);
}

} // namespace kalibr_teaching_cpp
