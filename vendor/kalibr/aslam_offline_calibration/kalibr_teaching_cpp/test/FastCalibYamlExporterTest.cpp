#include "kalibr_teaching_cpp/FastCalibYamlExporter.hpp"

#include <QFile>
#include <QTemporaryDir>
#include <QTextStream>

#include <iostream>

using kalibr_teaching_cpp::FastCalibYamlExporter;

namespace {

bool writeText(const QString &path, const QString &text) {
  QFile file(path);
  if (!file.open(QIODevice::WriteOnly | QIODevice::Text)) {
    return false;
  }
  QTextStream stream(&file);
  stream << text;
  return true;
}

QString readText(const QString &path) {
  QFile file(path);
  if (!file.open(QIODevice::ReadOnly | QIODevice::Text)) {
    return QString();
  }
  return QString::fromUtf8(file.readAll());
}

} // namespace

int main() {
  QTemporaryDir dir;
  if (!dir.isValid()) {
    std::cerr << "temporary directory creation failed\n";
    return 1;
  }

  const QString camchain = dir.filePath("curated-camchain.yaml");
  const QString output = dir.filePath("curated-fast-calib2-camera.yaml");
  const QString input =
      "cam0:\n"
      "  camera_model: pinhole\n"
      "  intrinsics: [2364.049767406230, 2368.875165893467, "
      "1211.209298385360, 1040.561211270159]\n"
      "  distortion_model: radtan\n"
      "  distortion_coeffs: [-0.051619025360610, 0.125944589327291, "
      "-0.0002140931408129925, 0.0006409200928440982]\n"
      "  rostopic: /camera/image_raw\n"
      "  resolution: [2448, 2048]\n";
  if (!writeText(camchain, input)) {
    std::cerr << "failed to write camchain fixture\n";
    return 1;
  }

  QString error;
  if (!FastCalibYamlExporter::exportFromCamchain(camchain, output, error)) {
    std::cerr << error.toStdString() << "\n";
    return 1;
  }

  const QString yaml = readText(output);
  const QStringList required = {
      "fx: 2364.049767406230",
      "fy: 2368.875165893467",
      "cx: 1211.209298385360",
      "cy: 1040.561211270159",
      "k1: -0.051619025360610",
      "k2: 0.125944589327291",
      "p1: -0.0002140931408129925",
      "p2: 0.0006409200928440982",
  };
  for (const QString &needle : required) {
    if (!yaml.contains(needle)) {
      std::cerr << "missing expected output: " << needle.toStdString()
                << "\nactual:\n"
                << yaml.toStdString() << "\n";
      return 1;
    }
  }

  return 0;
}
