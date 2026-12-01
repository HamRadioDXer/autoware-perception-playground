#include "kalibr_teaching_cpp/TeachingApi.hpp"
#include <QFile>
#include <QSaveFile>
#include <QJsonDocument>
#include <QJsonArray>
#include <QTimer>
#include <memory>

namespace kalibr_teaching_cpp {
TeachingApi::TeachingApi(QObject *parent) : QObject(parent), network_(this) {}
bool TeachingApi::setBaseUrl(const QString &text, QString &error) {
  QUrl url(text.trimmed());
  const bool local = url.host() == "localhost" || url.host() == "127.0.0.1" || url.host() == "::1";
  if (!url.isValid() || url.host().isEmpty() || !url.userInfo().isEmpty() ||
      !(url.scheme() == "https" || (url.scheme() == "http" && local)) ||
      (!url.path().isEmpty() && url.path() != "/") || url.hasQuery() || url.hasFragment()) {
    error = "请输入平台地址，例如 http://127.0.0.1:8000；远程连接需使用 HTTPS";
    return false;
  }
  url.setPath(""); base_ = url; clearToken(); return true;
}
QNetworkRequest TeachingApi::request(const QString &path) const {
  QUrl url = base_; url.setPath(path);
  QNetworkRequest req(url);
  req.setAttribute(QNetworkRequest::RedirectPolicyAttribute, QNetworkRequest::ManualRedirectPolicy);
  req.setRawHeader("Accept", "application/json");
  if (!token_.isEmpty()) req.setRawHeader("Authorization", "Bearer " + token_);
  if (!editor_.isEmpty()) { req.setRawHeader("X-Calibration-Editor", editor_); req.setRawHeader("X-Calibration-Version", QByteArray::number(version_)); }
  return req;
}
void TeachingApi::track(QNetworkReply *reply, int timeoutMs) {
  auto *timer = new QTimer(reply); timer->setSingleShot(true);
  connect(timer, &QTimer::timeout, reply, &QNetworkReply::abort);
  connect(reply, &QNetworkReply::finished, timer, &QTimer::stop); timer->start(timeoutMs);
}
QString TeachingApi::responseError(QNetworkReply *reply, const QByteArray &body) {
  const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
  if (reply->error() == QNetworkReply::NoError && status >= 200 && status < 300) return {};
  const auto obj = QJsonDocument::fromJson(body).object();
  QString message = obj.value("detail").toString();
  if (message.isEmpty() && obj.value("detail").isArray()) {
    QStringList errors;
    for (const auto &item : obj.value("detail").toArray()) errors << item.toObject().value("msg").toString();
    message = errors.join("；");
  }
  if (message.isEmpty()) message = obj.value("message").toString();
  if (message.isEmpty()) message = obj.value("error").toObject().value("message").toString();
  if (message.isEmpty()) message = obj.value("detail").toObject().value("message").toString();
  if (message.isEmpty()) message = reply->errorString();
  return QString("请求失败 (%1)：%2").arg(status).arg(message.left(2000));
}
QNetworkReply *TeachingApi::json(const QByteArray &method, const QString &path,
                               const QJsonObject &body, JsonDone done) {
  auto req = request(path); req.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
  auto *reply = method == "GET" ? network_.get(req)
      : network_.sendCustomRequest(req, method, QJsonDocument(body).toJson(QJsonDocument::Compact));
  track(reply);
  connect(reply, &QNetworkReply::finished, this, [this, reply, done] {
    const auto bytes = reply->isOpen() ? reply->readAll() : QByteArray{}; QString error = responseError(reply, bytes);
    QJsonParseError parse; const auto doc = QJsonDocument::fromJson(bytes, &parse);
    if (error.isEmpty() && parse.error != QJsonParseError::NoError) error = "平台响应不是有效的 JSON";
    const int v = reply->rawHeader("X-Calibration-Version").toInt(); if (v > version_) version_ = v;
    const QString code = doc.object().value("code").toString();
    if (code == "EDITOR_EXPIRED" || code == "EDITOR_REQUIRED" || code == "WORKSPACE_CHANGED") { clearEditor(); emit editorLost(); }
    done(doc.isArray() ? QJsonValue(doc.array()) : QJsonValue(doc.object()), error); reply->deleteLater();
  });
  return reply;
}
QNetworkReply *TeachingApi::upload(const QString &path, const QString &name, JsonDone done) {
  auto *file = new QFile(name, this);
  if (!file->open(QIODevice::ReadOnly)) { done({}, "无法读取待上传文件：" + file->errorString()); file->deleteLater(); return nullptr; }
  auto req = request(path); req.setHeader(QNetworkRequest::ContentTypeHeader, "application/octet-stream");
  req.setHeader(QNetworkRequest::ContentLengthHeader, file->size());
  auto *reply = network_.put(req, file); file->setParent(reply); track(reply, 30 * 60 * 1000);
  connect(reply, &QNetworkReply::uploadProgress, this, &TeachingApi::uploadProgress);
  connect(reply, &QNetworkReply::finished, this, [this, reply, done] {
    const int v = reply->rawHeader("X-Calibration-Version").toInt(); if (v > version_) version_ = v;
    const auto data = reply->isOpen() ? reply->readAll() : QByteArray{}; done(QJsonDocument::fromJson(data).object(), responseError(reply, data)); reply->deleteLater();
  });
  return reply;
}
QNetworkReply *TeachingApi::download(const QString &path, const QString &name, FileDone done) {
  auto file = std::make_shared<QSaveFile>(name);
  if (!file->open(QIODevice::WriteOnly)) { done("无法写入本地报告缓存：" + file->errorString()); return nullptr; }
  auto *reply = network_.get(request(path)); track(reply, 5 * 60 * 1000);
  auto error = std::make_shared<QString>();
  connect(reply, &QNetworkReply::readyRead, this, [reply, file, error] {
    const auto chunk = reply->readAll();
    if (file->write(chunk) != chunk.size()) { *error = file->errorString(); reply->abort(); }
  });
  connect(reply, &QNetworkReply::finished, this, [reply, file, error, done] {
    QString message = *error;
    if (message.isEmpty()) message = responseError(reply, {});
    if (message.isEmpty() && !file->commit()) message = file->errorString();
    if (!message.isEmpty()) file->cancelWriting();
    done(message); reply->deleteLater();
  });
  return reply;
}
QNetworkReply *TeachingApi::bytes(const QString &path, std::function<void(const QByteArray &, const QString &)> done) {
  auto *reply = network_.get(request(path)); track(reply);
  connect(reply, &QNetworkReply::finished, this, [reply, done] {
    const auto data = reply->isOpen() ? reply->readAll() : QByteArray{}; done(data, responseError(reply, data)); reply->deleteLater();
  }); return reply;
}
void TeachingApi::abortAll() { for (auto *reply : network_.findChildren<QNetworkReply *>()) reply->abort(); }
}
