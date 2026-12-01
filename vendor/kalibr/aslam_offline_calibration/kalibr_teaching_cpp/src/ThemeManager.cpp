#include "kalibr_teaching_cpp/ThemeManager.hpp"

#include "kalibr_teaching_cpp/AppSettings.hpp"

#include <QFile>

#include <cstdlib>

static void initializeWorkbenchResources() { Q_INIT_RESOURCE(workbench); }

namespace kalibr_teaching_cpp {

static QString themeFileName(const QString& themeId) {
  if (themeId == UiTheme::kDarkIndustrial) return "theme_dark_industrial.qss";
  if (themeId == UiTheme::kLight) return "theme.qss";
  return "theme_workbench.qss";
}

static QString resolveThemePath(const QString& fileName) {
  return ":/kalibr/" + fileName;
}

QString ThemeManager::stylesheetForTheme(const QString& themeId) {
  static const bool initialized = [] { initializeWorkbenchResources(); return true; }();
  (void)initialized;
  QFile f(resolveThemePath(themeFileName(themeId)));
  if (!f.open(QIODevice::ReadOnly)) return QString();
  QString style=QString::fromUtf8(f.readAll());
  if (themeId==UiTheme::kDarkIndustrial) {
    style += "\nQLabel[role=title] { font-size: 20px; font-weight: 600; }"
             "QLabel[role=section] { font-size: 15px; font-weight: 600; }"
             "QLabel[role=metric] { font-size: 24px; }"
             "QLabel#plotTitle { font-size: 13px; } QLabel#plotHint { font-size: 12px; max-height: 70px; }"
             "QLabel[coverage=covered] { background: #236649; color: white; border-radius: 3px; padding: 3px; }"
             "QLabel[coverage=empty] { border: 1px solid #798493; border-radius: 3px; padding: 3px; }";
  }
  QFile layout(resolveThemePath("workbench_layout.qss"));
  if (layout.open(QIODevice::ReadOnly)) style += '\n' + QString::fromUtf8(layout.readAll());
  return style;
}

QString ThemeManager::displayName(const QString& themeId) {
  if (themeId == UiTheme::kDarkIndustrial) return "暗黑工业风";
  if (themeId == UiTheme::kLight) return "浅色工作台（洋红）";
  return "深蓝工作台（默认）";
}

QPalette ThemeManager::paletteForTheme(const QString &theme) {
  QPalette p;
  const bool light = theme == UiTheme::kLight;
  p.setColor(QPalette::Window, QColor(light ? "#eef2f7" : "#111820"));
  p.setColor(QPalette::WindowText, QColor(light ? "#25364a" : "#e1e9f2"));
  p.setColor(QPalette::Base, QColor(light ? "#ffffff" : "#151e28"));
  p.setColor(QPalette::AlternateBase, QColor(light ? "#eef2f6" : "#19232e"));
  p.setColor(QPalette::Text, p.color(QPalette::WindowText));
  p.setColor(QPalette::Button, QColor(light ? "#e5ebf2" : "#243444"));
  p.setColor(QPalette::ButtonText, p.color(QPalette::WindowText));
  p.setColor(QPalette::Mid, QColor(light ? "#a6b3c1" : "#516379"));
  p.setColor(QPalette::Highlight, QColor(theme == UiTheme::kDarkIndustrial ? "#bd8128" : light ? "#c2185b" : "#337dcc"));
  p.setColor(QPalette::HighlightedText, Qt::white);
  p.setColor(QPalette::ToolTipBase, p.color(QPalette::Button));
  p.setColor(QPalette::ToolTipText, p.color(QPalette::Text));
  p.setColor(QPalette::Disabled, QPalette::Text, QColor(light ? "#8a97a6" : "#708198"));
  p.setColor(QPalette::Disabled, QPalette::ButtonText, p.color(QPalette::Disabled, QPalette::Text));
  return p;
}

}  // namespace kalibr_teaching_cpp
