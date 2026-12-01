#pragma once

#include <QString>
#include <QPalette>

namespace kalibr_teaching_cpp {

class ThemeManager {
 public:
  static QString stylesheetForTheme(const QString& themeId);
  static QString displayName(const QString& themeId);
  static QPalette paletteForTheme(const QString& themeId);
};

}  // namespace kalibr_teaching_cpp
