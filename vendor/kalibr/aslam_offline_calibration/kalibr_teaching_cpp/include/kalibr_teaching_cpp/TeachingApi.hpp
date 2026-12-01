#pragma once
#include <QObject>
#include <QJsonObject>
#include <QJsonValue>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QUrl>
#include <functional>

namespace kalibr_teaching_cpp {
// A single in-memory bearer token; never persisted in AppSettings or URLs.
class TeachingApi : public QObject {
  Q_OBJECT
public:
  using JsonDone = std::function<void(const QJsonValue &, const QString &)>;
  using FileDone = std::function<void(const QString &)>;
  explicit TeachingApi(QObject *parent = nullptr);
  bool setBaseUrl(const QString &url, QString &error);
  void setToken(const QString &token) { token_ = token.toUtf8(); }
  void setEditor(const QString &token, int version) { editor_ = token.toUtf8(); version_ = version; }
  void clearEditor() { editor_.clear(); version_ = 0; }
  void setVersion(int version) { version_ = std::max(version_, version); }
  void clearToken() { clearEditor(); token_.fill('\0'); token_.clear(); }
  QNetworkReply *json(const QByteArray &method, const QString &path,
                      const QJsonObject &body, JsonDone done);
  QNetworkReply *upload(const QString &path, const QString &file, JsonDone done);
  QNetworkReply *download(const QString &path, const QString &file, FileDone done);
  QNetworkReply *bytes(const QString &path, std::function<void(const QByteArray &, const QString &)> done);
  void abortAll();
  static QString responseError(QNetworkReply *reply, const QByteArray &body);
signals:
  void editorLost();
  void uploadProgress(qint64 sent, qint64 total);
private:
  QNetworkRequest request(const QString &path) const;
  void track(QNetworkReply *reply, int timeoutMs = 60000);
  QNetworkAccessManager network_;
  QUrl base_{"http://127.0.0.1:8000"};
  QByteArray token_, editor_;
  int version_ = 0;
};
}
