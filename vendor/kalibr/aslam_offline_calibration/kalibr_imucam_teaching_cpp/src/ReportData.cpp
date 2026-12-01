#include "kalibr_imucam_teaching_cpp/ReportData.hpp"

#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>

namespace kalibr_imucam_teaching_cpp {

namespace {

QVector3D readVec3(const QJsonArray& a) {
  if (a.size() < 3) return QVector3D();
  return QVector3D(static_cast<float>(a[0].toDouble()), static_cast<float>(a[1].toDouble()),
                   static_cast<float>(a[2].toDouble()));
}

Vec3Series readVec3Series(const QJsonObject& obj) {
  Vec3Series out;
  const QJsonArray times = obj.value("t").toArray();
  const QJsonArray values = obj.value("v").toArray();
  const int n = std::min(times.size(), values.size());
  out.t.reserve(n);
  out.v.reserve(n);
  for (int i = 0; i < n; ++i) {
    out.t.append(times[i].toDouble());
    out.v.append(readVec3(values[i].toArray()));
  }
  return out;
}

QVector<QPointF> readPointSeries(const QJsonArray& arr) {
  QVector<QPointF> out;
  out.reserve(arr.size());
  for (const QJsonValue& v : arr) {
    const QJsonArray p = v.toArray();
    if (p.size() >= 2) out.append(QPointF(p[0].toDouble(), p[1].toDouble()));
  }
  return out;
}

}  // namespace

bool ReportDataLoader::load(const QString& path, ImucamReport& out, QString& error) {
  QFile file(path);
  if (!file.open(QIODevice::ReadOnly)) {
    error = "无法打开: " + path;
    return false;
  }
  QJsonParseError parseError;
  const QJsonDocument doc = QJsonDocument::fromJson(file.readAll(), &parseError);
  if (parseError.error != QJsonParseError::NoError || !doc.isObject()) {
    error = "JSON 格式无效: " + parseError.errorString();
    return false;
  }

  out = ImucamReport();
  const QJsonObject root = doc.object();
  out.summary = root.value("summary_text").toString();
  out.trajectory = readVec3Series(root.value("trajectory").toObject());

  const QJsonArray imus = root.value("imus").toArray();
  for (const QJsonValue& value : imus) {
    const QJsonObject obj = value.toObject();
    ImuReport imu;
    imu.imu_id = obj.value("imu_id").toInt();
    imu.topic = obj.value("topic").toString();
    imu.sample_dt_ms = readPointSeries(obj.value("sample_dt_ms").toArray());
    imu.gyro_sigma = obj.value("gyro_sigma").toDouble();
    imu.accel_sigma = obj.value("accel_sigma").toDouble();
    imu.gyro_measured = readVec3Series(obj.value("gyro_measured").toObject());
    imu.gyro_predicted = readVec3Series(obj.value("gyro_predicted").toObject());
    imu.gyro_error = readVec3Series(obj.value("gyro_error").toObject());
    imu.gyro_bias = readVec3Series(obj.value("gyro_bias").toObject());
    imu.accel_measured = readVec3Series(obj.value("accel_measured").toObject());
    imu.accel_predicted = readVec3Series(obj.value("accel_predicted").toObject());
    imu.accel_error = readVec3Series(obj.value("accel_error").toObject());
    imu.accel_bias = readVec3Series(obj.value("accel_bias").toObject());
    out.imus.append(imu);
  }

  const QJsonArray cameras = root.value("cameras").toArray();
  for (const QJsonValue& value : cameras) {
    const QJsonObject obj = value.toObject();
    CameraReport cam;
    cam.cam_id = obj.value("cam_id").toInt();
    const QJsonArray points = obj.value("reprojection_errors").toArray();
    cam.reprojection_errors.reserve(points.size());
    cam.view_index.reserve(points.size());
    for (const QJsonValue& pv : points) {
      const QJsonArray p = pv.toArray();
      if (p.size() >= 3) {
        cam.reprojection_errors.append(QPointF(p[0].toDouble(), p[1].toDouble()));
        cam.view_index.append(p[2].toInt());
      }
    }
    out.cameras.append(cam);
  }

  return true;
}

}  // namespace kalibr_imucam_teaching_cpp
