#pragma once

#include <QString>

namespace kalibr_teaching_cpp {

class FastCalibYamlExporter {
public:
  static bool exportFromCamchain(const QString &camchainPath,
                                 const QString &outputPath, QString &error);
};

} // namespace kalibr_teaching_cpp
