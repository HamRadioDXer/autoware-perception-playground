#include "kalibr_teaching_cpp/CalibReportData.hpp"

#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <cmath>

namespace kalibr_teaching_cpp {

static bool finiteVector(const QJsonValue &value, int length) {
  const auto a = value.toArray();
  if (a.size() != length) return false;
  for (const auto &x : a) if (!x.isDouble() || !std::isfinite(x.toDouble())) return false;
  return true;
}

static QVector3D readVec3(const QJsonArray& a) {
  if (a.size() < 3) return QVector3D();
  return QVector3D(a.at(0).toDouble(), a.at(1).toDouble(), a.at(2).toDouble());
}

static QVector2D readVec2(const QJsonArray& a) {
  if (a.size() < 2) return QVector2D();
  return QVector2D(static_cast<float>(a.at(0).toDouble()),
                   static_cast<float>(a.at(1).toDouble()));
}

static QVector4D readQuat(const QJsonArray& a) {
  if (a.size() < 4) return QVector4D(0, 0, 0, 1);
  return QVector4D(static_cast<float>(a.at(0).toDouble()), static_cast<float>(a.at(1).toDouble()),
                   static_cast<float>(a.at(2).toDouble()), static_cast<float>(a.at(3).toDouble()));
}

bool CalibReportLoader::load(const QString& path, CalibReportData& out, QString& error) {
  out = CalibReportData();
  error.clear();
  QFile f(path);
  if (!f.open(QIODevice::ReadOnly)) {
    error = "无法打开: " + path;
    return false;
  }
  const QJsonDocument doc = QJsonDocument::fromJson(f.readAll());
  if (!doc.isObject()) {
    error = "JSON 格式无效";
    return false;
  }
  const QJsonObject root = doc.object();
  const QJsonArray cams = root.value("cameras").toArray();
  if (cams.isEmpty()) {
    error = "缺少 cameras 数组";
    return false;
  }

  out.cameras.clear();
  for (const QJsonValue& cv : cams) {
    if (!cv.isObject()) continue;
    const QJsonObject co = cv.toObject();
    CalibCameraReport cam;
    cam.cam_id = co.value("cam_id").toInt(0);
    const QJsonArray res = co.value("resolution").toArray();
    if (res.size() >= 2) {
      cam.width = res.at(0).toInt();
      cam.height = res.at(1).toInt();
    }

    const QJsonArray poses = co.value("poses").toArray();
    for (const QJsonValue& pv : poses) {
      const QJsonObject po = pv.toObject();
      if (!finiteVector(po.value("t"),3) || !finiteVector(po.value("q"),4)) {
        error = "报告中包含无效位姿"; return false;
      }
      CalibPose pose;
      pose.timestamp = po.value("timestamp").toDouble();
      pose.t = readVec3(po.value("t").toArray());
      pose.q = readQuat(po.value("q").toArray());
      if (pose.q.lengthSquared()<1e-12f) { error="报告位姿四元数为零"; return false; }
      cam.poses.push_back(pose);
    }

    for (const QJsonValue& v : co.value("polar_error").toArray()) {
      if (!finiteVector(v,2)) { error="极角误差数据无效"; return false; }
      cam.polar_error.push_back(readVec2(v.toArray()));
    }
    for (const QJsonValue& v : co.value("azimuthal_error").toArray()) {
      if (!finiteVector(v,2)) { error="方位角误差数据无效"; return false; }
      cam.azimuthal_error.push_back(readVec2(v.toArray()));
    }

    const QJsonObject reproj = co.value("reprojection").toObject();
    for (const QJsonValue& v : reproj.value("corners").toArray()) {
      if (!finiteVector(v,2)) { error="重投影角点数据无效"; return false; }
      cam.reproj_corners.push_back(readVec2(v.toArray()));
    }
    for (const QJsonValue& v : reproj.value("errors").toArray()) {
      if (!finiteVector(v,2)) { error="重投影误差数据无效，不能计算 RMS"; return false; }
      cam.reproj_errors.push_back(readVec2(v.toArray()));
    }
    for (const QJsonValue& v : reproj.value("view_index").toArray()) {
      if (!v.isDouble() || v.toDouble()!=v.toInt()) { error="重投影视角索引无效"; return false; }
      cam.reproj_view_index.push_back(v.toInt());
    }

    const size_t n = cam.reproj_corners.size();
    if (cam.reproj_errors.size() != n || cam.reproj_view_index.size() != n) {
      error = QString("cam%1 reprojection 数组长度不一致").arg(cam.cam_id);
      return false;
    }

    out.cameras.push_back(cam);
  }

  const QJsonArray targetGrid = root.value("target_grid").toArray();
  if (!targetGrid.isEmpty()) {
    out.target_grid_rows = root.value("target_grid_rows").toInt(0);
    out.target_grid_cols = root.value("target_grid_cols").toInt(0);
    for (const QJsonValue& v : targetGrid) {
      if (!finiteVector(v,3)) { error="标定板网格坐标无效"; return false; }
      out.target_grid.push_back(readVec3(v.toArray()));
    }
    if (out.target_grid_rows<=0 || out.target_grid_cols<=0 ||
        int64_t(out.target_grid_rows)*out.target_grid_cols!=int64_t(out.target_grid.size())) {
      error="标定板网格行列数与坐标数量不一致"; return false;
    }
  }

  if (out.cameras.empty()) {
    error = "未解析到任何相机数据";
    return false;
  }
  return true;
}

}  // namespace kalibr_teaching_cpp
