#include "kalibr_teaching_cpp/TeachingWindow.hpp"
#include <QBuffer>
#include <QCryptographicHash>
#include <QFile>
#include <QHostAddress>
#include <QJsonDocument>
#include <QTcpServer>
#include <QTcpSocket>
#include <QTest>
#include <QSignalBlocker>

namespace kalibr_teaching_cpp {
struct HttpRequest {
  QByteArray method, path, body;
  QHash<QByteArray, QByteArray> headers;
};
class FixtureServer : public QTcpServer {
public:
  std::function<QPair<int, QByteArray>(const HttpRequest &)> handler;
  QList<HttpRequest> requests;
  QHash<QString, QJsonObject> workspaces;
  FixtureServer() {
    listen(QHostAddress::LocalHost);
    connect(this, &QTcpServer::newConnection, this, [this] {
      while (hasPendingConnections()) {
        auto *socket = nextPendingConnection(); auto bytes = std::make_shared<QByteArray>(); auto handled = std::make_shared<bool>(false);
        connect(socket, &QTcpSocket::readyRead, this, [this, socket, bytes, handled] {
          *bytes += socket->readAll(); if (*handled) return;
          const auto end = bytes->indexOf("\r\n\r\n"); if (end < 0) return;
          const auto lines = bytes->left(end).split('\n'); const auto first = lines.first().trimmed().split(' ');
          HttpRequest request; request.method = first.at(0); request.path = first.at(1);
          for (int i = 1; i < lines.size(); ++i) { const int colon = lines[i].indexOf(':'); if (colon >= 0) request.headers.insert(lines[i].left(colon).toLower(), lines[i].mid(colon + 1).trimmed()); }
          const qint64 length = request.headers.value("content-length").toLongLong(); if (bytes->size() - end - 4 < length) return;
          request.body = bytes->mid(end + 4, length); *handled = true; requests.append(request);
          auto response = handler ? handler(request) : qMakePair(200, QByteArray("{}"));
          const auto workspace_key = request.path.left(request.path.lastIndexOf('/'));
          auto &workspace = workspaces[workspace_key];
          if (request.path.endsWith("/editor")) {
            QJsonObject value = workspace; value["version"] = 1; value["editor_token"] = "fixture-editor"; value["editor_kind"] = "qt";
            response = qMakePair(200, QJsonDocument(value).toJson(QJsonDocument::Compact));
          }
          if (request.path.endsWith("/workspace") && request.method == "PUT") {
            workspace = QJsonDocument::fromJson(request.body).object(); workspace["version"] = 1;
            response = qMakePair(200, QJsonDocument(workspace).toJson(QJsonDocument::Compact));
          }
          socket->write("HTTP/1.1 " + QByteArray::number(response.first) + " Test\r\nContent-Length: " + QByteArray::number(response.second.size()) + "\r\nConnection: close\r\nContent-Type: application/json\r\n\r\n" + response.second);
          socket->disconnectFromHost();
        });
        connect(socket, &QTcpSocket::disconnected, socket, &QTcpSocket::deleteLater);
      }
    });
  }
  QString url() const { return QString("http://127.0.0.1:%1").arg(serverPort()); }
};
class TeachingModeTest : public QObject {
  Q_OBJECT
private:
  static QByteArray json(const QJsonObject &obj) { return QJsonDocument(obj).toJson(QJsonDocument::Compact); }
  static QJsonObject course() {
    return {{"version", "test"}, {"model", "pinhole-radtan"}, {"board", QJsonObject{{"tagCols", 7}, {"tagRows", 7}, {"tagSize", .08}, {"tagSpacing", .3}}},
      {"min_train", 2}, {"max_train", 80}, {"max_capture_sec", 180}, {"cameras", QJsonArray{QJsonObject{{"id", "front"}, {"name", "前相机"}}}},
      {"answers", QJsonArray{QJsonObject{{"id", "model"}, {"kind", "choice"}, {"prompt", "选择模型"}, {"options", QJsonArray{QJsonObject{{"id", "a"}, {"label", "针孔"}}}}}}}};
  }
  static QJsonObject frame(int id, const QString &split, bool detected = true) {
    return {{"id", id}, {"split", split}, {"detected", detected}, {"width", 1920}, {"height", 1080}, {"corner_count", detected ? 196 : 0}, {"screen_zone", "screen_center"}, {"distance", "dist_mid"}, {"tilts", QJsonArray{"tilt_yaw_left"}}};
  }
  static QJsonObject session(bool readonly = false) {
    return {{"id", 42}, {"status", readonly ? "REPORT_READY" : "RUNNING"}, {"submission_id", readonly ? 9 : 0}, {"steps", QJsonArray{QJsonObject{{"step_code", "configure"}, {"status", "COMPLETED"}}}}};
  }
private slots:
  void platformLoginBindsExactSessionWithoutPassword() {
    FixtureServer server;
    server.handler = [](const HttpRequest &request) {
      if (request.path == "/api/v1/auth/workbench/exchange") return qMakePair(200, json({
        {"session_id", 42}, {"access_token", "handoff-memory-token"}, {"user", QJsonObject{{"role", "student"}, {"display_name", "平台学生"}}}}));
      if (request.path == "/api/v1/sessions/42") { auto data = session(); data["experiment_code"] = "EXP04"; return qMakePair(200, json(data)); }
      if (request.path.endsWith("/calibration")) return qMakePair(200, json({{"course", course()}}));
      return qMakePair(200, QByteArray("[]"));
    };
    TeachingWindow w; w.setAttribute(Qt::WA_DeleteOnClose, false);
    w.loginFromPlatform(server.url(), QString(43, 'x'), 42);
    QVERIFY(w.username_edit_->isHidden()); QVERIFY(w.password_->isHidden()); QVERIFY(w.login_->isHidden());
    QTRY_COMPARE(w.session_id_, 42); QTRY_VERIFY(!w.course_.isEmpty());
    QCOMPARE(w.username_, QString("平台学生")); QVERIFY(w.password_->text().isEmpty());
    QVERIFY(w.identity_->text().contains("#42"));
    bool exchanged = false;
    for (const auto &request : server.requests) {
      QVERIFY(request.path != "/api/v1/auth/login");
      QVERIFY(request.path != "/api/v1/experiments/EXP04/sessions");
      if (request.path == "/api/v1/auth/workbench/exchange") {
        exchanged = true; QVERIFY(request.headers.value("authorization").isEmpty());
        QCOMPARE(QJsonDocument::fromJson(request.body).object().value("ticket").toString(), QString(43, 'x'));
      } else QCOMPARE(request.headers.value("authorization"), QByteArray("Bearer handoff-memory-token"));
    }
    QVERIFY(exchanged);
  }
  void platformLoginRejectsWrongSessionAndDoesNotFallBackToPassword() {
    FixtureServer server;
    server.handler = [](const HttpRequest &) { return qMakePair(200, json({{"session_id", 99}, {"access_token", "wrong-token"}, {"user", QJsonObject{{"role", "student"}}}})); };
    TeachingWindow w; w.setAttribute(Qt::WA_DeleteOnClose, false);
    w.loginFromPlatform(server.url(), QString(43, 'x'), 42);
    QTRY_VERIFY(!w.busy_); QCOMPARE(w.session_id_, 0); QCOMPARE(server.requests.size(), 1);
    QVERIFY(w.status_->text().contains("不匹配")); QVERIFY(w.login_->isHidden()); QVERIFY(w.password_->isHidden());
  }
  void realPlatformSmoke() {
    const QString url = qEnvironmentVariable("KALIBR_TEACHING_SMOKE_API");
    if (url.isEmpty()) QSKIP("Set KALIBR_TEACHING_SMOKE_API and student credentials for opt-in real API smoke; leaves an unsubmitted session");
    const QString username = qEnvironmentVariable("KALIBR_TEACHING_SMOKE_USERNAME");
    const QString password = qEnvironmentVariable("KALIBR_TEACHING_SMOKE_PASSWORD");
    QVERIFY2(!username.isEmpty() && !password.isEmpty(), "Smoke credentials must be supplied through environment");
    TeachingWindow w; w.setAttribute(Qt::WA_DeleteOnClose, false);
    w.server_->setText(url); w.username_edit_->setText(username); w.password_->setText(password);
    w.login(); QTRY_VERIFY_WITH_TIMEOUT(w.session_id_ > 0, 15000);
    QTRY_VERIFY_WITH_TIMEOUT(!w.course_.isEmpty() && !w.answers_.isEmpty(), 15000);
    QVERIFY(!w.readonly_); QCOMPARE(w.submission_id_, 0); QVERIFY(w.password_->text().isEmpty());
    const auto board = w.course_.value("board").toObject();
    w.model_->setCurrentText(w.course_.value("model").toString());
    w.cols_->setValue(board.value("tagCols").toInt()); w.rows_->setValue(board.value("tagRows").toInt());
    w.size_->setValue(board.value("tagSize").toDouble()); w.spacing_->setValue(board.value("tagSpacing").toDouble());
    w.saveConfiguration(); QTRY_VERIFY_WITH_TIMEOUT(!w.busy_, 15000);
    QTRY_VERIFY_WITH_TIMEOUT(w.status_->text().contains("配置已由平台核对"), 15000);
    QTRY_VERIFY_WITH_TIMEOUT(w.state_.value("configuration").toObject().value("valid").toBool(), 15000);
    for (int i = 0; i < 3; ++i) { w.refresh(); QTest::qWait(300); }
    QCOMPARE(w.session_.value("experiment_code").toString(), QString("EXP04"));
    QCOMPARE(w.session_.value("id").toInt(), w.session_id_); QVERIFY(!w.readonly_); QCOMPARE(w.submission_id_, 0);
    qInfo("Real platform Qt smoke: EXP04 session %d, configuration valid, %d objective questions; left unsubmitted", w.session_id_, w.answers_.size());
  }
  void realWorkspaceHandoff() {
    const QString url=qEnvironmentVariable("KALIBR_TEACHING_SMOKE_API");
    if(url.isEmpty()) QSKIP("Real API handoff requires an isolated prepared session");
    TeachingWindow w; w.setAttribute(Qt::WA_DeleteOnClose,false);
    w.server_->setText(url);w.username_edit_->setText(qEnvironmentVariable("KALIBR_TEACHING_SMOKE_USERNAME"));w.password_->setText(qEnvironmentVariable("KALIBR_TEACHING_SMOKE_PASSWORD"));
    w.login();QTRY_VERIFY_WITH_TIMEOUT(w.editing_,15000);QTRY_VERIFY_WITH_TIMEOUT(w.frames_.size()>40,15000);
    QCOMPARE(w.selected_.size(),3);
    QList<int> candidates;for(const auto &f:w.frames_){const auto o=f.toObject();if(o.value("split")=="train"&&o.value("detected").toBool())candidates.append(o.value("id").toInt());}
    QVERIFY(candidates.size()>=40);QSet<int> chosen;for(int i=0;i<40;++i)chosen.insert(candidates.at(qRound(i*(candidates.size()-1)/39.)));
    {QSignalBlocker block(w.frame_table_);for(int row=0;row<w.frames_.size();++row)w.frame_table_->item(row,0)->setCheckState(chosen.contains(w.frames_.at(row).toObject().value("id").toInt())?Qt::Checked:Qt::Unchecked);}
    w.selected_=chosen;w.selectionChanged();w.saveSelection(true);
    QTRY_COMPARE_WITH_TIMEOUT(w.active_job_.value("kind").toString(),QString("CALIBRATE"),15000);
    const auto screenshot=qEnvironmentVariable("KALIBR_TEACHING_SCREENSHOT");if(!screenshot.isEmpty()){w.resize(1380,880);w.show();QTest::qWait(200);QVERIFY(w.grab().save(screenshot));}
    w.releaseEditor();QTRY_VERIFY_WITH_TIMEOUT(!w.editing_,10000);w.close();
    qInfo("Real Qt restored 3 Web-selected frames, saved 40, queued calibration, released editor");
  }
  void uploadIsStreamingAndCredentialsStayInHeaders() {
    FixtureServer server; TeachingApi api; QString error;
    QVERIFY(!api.setBaseUrl("http://remote.example:8000", error));
    QVERIFY(!api.setBaseUrl("https://user:password@example.org", error));
    QVERIFY(api.setBaseUrl(server.url(), error)); api.setToken("private-test-token");
    QTemporaryDir temp; const QString path = temp.path() + "/large.mcap"; QFile file(path); QVERIFY(file.open(QIODevice::WriteOnly));
    const QByteArray content(1024 * 1024 * 3 + 17, 'x'); QCOMPARE(file.write(content), qint64(content.size())); file.close();
    server.handler = [](const HttpRequest &) { return qMakePair(200, QByteArray("{\"uploaded\":true}")); };
    bool finished = false; QString failure;
    api.upload("/api/v1/sessions/42/calibration/datasets/d/files/0", path, [&](const QJsonValue &value, const QString &err) { failure = err; finished = value.toObject().value("uploaded").toBool(); });
    QTRY_VERIFY_WITH_TIMEOUT(finished, 10000); QVERIFY2(failure.isEmpty(), qPrintable(failure));
    QCOMPARE(server.requests.size(), 1); const auto request = server.requests.first(); QCOMPARE(request.method, QByteArray("PUT"));
    QCOMPARE(request.headers.value("authorization"), QByteArray("Bearer private-test-token"));
    QCOMPARE(QCryptographicHash::hash(request.body, QCryptographicHash::Sha256), QCryptographicHash::hash(content, QCryptographicHash::Sha256));
    QVERIFY(!request.path.contains("private-test-token"));
    api.clearToken(); bool complete = false;
    api.json("GET", "/clean", {}, [&](const QJsonValue &, const QString &) { complete = true; });
    QTRY_VERIFY(complete); QVERIFY(!server.requests.last().headers.contains("authorization"));
  }
  void failedDownloadsNeverReplaceExistingReport() {
    FixtureServer server; TeachingApi api; QString error; QVERIFY(api.setBaseUrl(server.url(), error));
    QTemporaryDir dir; const QString name = dir.path() + "/report.pdf"; QFile file(name); QVERIFY(file.open(QIODevice::WriteOnly)); file.write("existing-report"); file.close();
    server.handler = [](const HttpRequest &) { return qMakePair(403, QByteArray("{\"detail\":\"forbidden\"}")); };
    bool done = false; QString failure; api.download("/artifact", name, [&](const QString &err) { done = true; failure = err; });
    QTRY_VERIFY(done); QVERIFY(!failure.isEmpty()); QVERIFY(file.open(QIODevice::ReadOnly)); QCOMPARE(file.readAll(), QByteArray("existing-report"));
  }
  void loginBindsSessionAndRestoresAnswers() {
    FixtureServer server; server.handler = [](const HttpRequest &request) {
      if (request.path == "/api/v1/auth/login") return qMakePair(200, json({{"access_token", "login-token"}, {"user", QJsonObject{{"display_name", "学生甲"}, {"role", "student"}}}}));
      if (request.path == "/api/v1/experiments/EXP04/sessions" || request.path == "/api/v1/sessions/42") return qMakePair(200, json(session()));
      if (request.path.endsWith("/answers")) return qMakePair(200, QByteArray("[{\"question_id\":\"model\",\"answer_text\":\"a\"}]"));
      if (request.path.endsWith("/calibration")) return qMakePair(200, json({{"course", course()}, {"datasets", QJsonArray{}}, {"configuration", QJsonObject{{"valid", true}}}}));
      return qMakePair(404, QByteArray("{}"));
    };
    TeachingWindow window; window.setAttribute(Qt::WA_DeleteOnClose, false); window.server_->setText(server.url()); window.username_edit_->setText("student01"); window.password_->setText("secret");
    window.login(); QTRY_COMPARE(window.session_id_, 42); QTRY_VERIFY(window.answers_.contains("model")); QTRY_COMPARE(window.answers_.value("model")->currentData().toString(), QString("a"));
    QCOMPARE(window.password_->text(), QString()); QVERIFY(window.identity_->text().contains("学生甲")); QVERIFY(window.workspace_->isEnabled());
    bool sentCredentials = false; for (const auto &request : server.requests) if (request.path == "/api/v1/auth/login") { QCOMPARE(QJsonDocument::fromJson(request.body).object().value("password").toString(), QString("secret")); sentCredentials = true; }
    QVERIFY(sentCredentials); QVERIFY(!window.login_->isEnabled());
  }
  void importInspectRunSubmitAndRetryThroughHttp() {
    FixtureServer server;
    QJsonObject configuration{{"valid", true}, {"model", "pinhole-radtan"}, {"board", course().value("board")}};
    QJsonObject dataset{{"id", "dataset-live"}, {"name", "test-bag"}, {"status", "IMPORTED"}, {"streams", QJsonArray{QJsonObject{{"id", "stream-0"}, {"name", "/camera"}, {"count", 4}}}}};
    QJsonObject selection, latest;
    bool uploaded = false, inspected = false, submitted = false;
    int fileCount = 0;
    server.handler = [&](const HttpRequest &request) -> QPair<int, QByteArray> {
      if (request.path == "/api/v1/sessions/43/calibration") return {200, json({{"course", course()}, {"configuration", configuration}, {"datasets", QJsonArray{}}})};
      if (request.path == "/api/v1/sessions/43") return {200, json({{"id", 43}, {"status", "CREATED"}})};
      if (request.path.endsWith("/datasets") && request.method == "POST") { uploaded = true; return {200, json(dataset)}; }
      if (request.method == "PUT" && request.path.contains("/files/")) { ++fileCount; return {200, QByteArray("{\"uploaded\":true}")}; }
      if (request.path.endsWith("/commit")) return {200, json(dataset)};
      if (request.path.endsWith("/inspect")) return {200, json({{"id", "inspect-job"}, {"dataset_id", "dataset-live"}, {"kind", "INSPECT"}, {"status", "QUEUED"}})};
      if (request.path.endsWith("/jobs/inspect-job")) { inspected = true; dataset["status"] = "READY"; return {200, json({{"id", "inspect-job"}, {"dataset_id", "dataset-live"}, {"kind", "INSPECT"}, {"status", "SUCCEEDED"}})}; }
      if (request.path.endsWith("/frames")) return {200, json({{"frames", QJsonArray{frame(3, "train"), frame(18, "validation"), frame(53, "train")}}})};
      if (request.path.endsWith("/selection") && request.method == "POST") { selection = QJsonDocument::fromJson(request.body).object(); return {200, json(selection)}; }
      if (request.path.endsWith("/runs")) return {200, json({{"id", "solve-job"}, {"dataset_id", "dataset-live"}, {"kind", "CALIBRATE"}, {"status", "QUEUED"}})};
      if (request.path.endsWith("/jobs/solve-job")) { latest = {{"id", "solve-job"}, {"dataset_id", "dataset-live"}, {"kind", "CALIBRATE"}, {"status", "SUCCEEDED"}, {"result", QJsonObject{{"artifacts", QJsonArray{}}}}}; return {200, json(latest)}; }
      if (request.path.endsWith("/answers")) return {200, QByteArray("[]")};
      if (request.path.endsWith("/submit")) { submitted = true; return {200, json({{"id", 9}})}; }
      if (request.path.endsWith("/retry")) return {200, json({{"id", 43}, {"status", "CREATED"}})};
      if (request.path.endsWith("/calibration")) return {200, json({{"course", course()}, {"configuration", configuration}, {"datasets", uploaded ? QJsonArray{dataset} : QJsonArray{}}, {"selection", selection}, {"latest_result", latest}, {"acceptance", QJsonObject{{"completed", !latest.isEmpty()}, {"passed", false}}}})};
      if (request.path == "/api/v1/sessions/42") return {200, json(session(submitted))};
      if (request.path.endsWith("/image")) { QImage image(20, 20, QImage::Format_RGB32); image.fill(Qt::blue); QByteArray png; QBuffer b(&png); b.open(QIODevice::WriteOnly); image.save(&b, "PNG"); return {200, png}; }
      return {404, QByteArray("{}")};
    };
    TeachingWindow w; w.setAttribute(Qt::WA_DeleteOnClose, false); QString error; QVERIFY(w.api_.setBaseUrl(server.url(), error)); w.bindSession(session()); QTRY_VERIFY(w.editing_);
    w.state_["configuration"] = configuration; w.applyCourse(course());
    QTemporaryDir input; QStringList files;
    for (const auto &name : {QString("metadata.yaml"), QString("data.db3")}) { files << input.path() + "/" + name; QFile f(files.last()); QVERIFY(f.open(QIODevice::WriteOnly)); f.write("fixture-bytes"); }
    w.importFiles("test-bag", files); QTRY_VERIFY(!w.busy_); QTRY_COMPARE(w.dataset_, QString("dataset-live")); QCOMPARE(fileCount, 2); QCOMPARE(w.streams_->currentData().toString(), QString("stream-0"));
    w.inspectDataset(); QTRY_COMPARE(w.active_job_.value("id").toString(), QString("inspect-job")); w.pollJob(); QTRY_VERIFY(w.active_job_.isEmpty()); QTRY_COMPARE(w.frames_.size(), 3); QVERIFY(inspected);
    w.frame_table_->setCurrentCell(0, 1); w.toggleCurrent(); w.frame_table_->setCurrentCell(2, 1); w.toggleCurrent(); QCOMPARE(w.selected_.size(), 2);
    w.saveSelection(true); QTRY_COMPARE(w.active_job_.value("id").toString(), QString("solve-job")); QCOMPARE(selection.value("frame_ids").toArray(), QJsonArray({3, 53}));
    w.pollJob(); QTRY_VERIFY(w.active_job_.isEmpty()); QTRY_VERIFY(w.submit_->isEnabled());
    w.answers_.value("model")->setCurrentIndex(1); w.saveAnswers(true); QTRY_VERIFY(submitted); QTRY_VERIFY(w.readonly_); QVERIFY(w.report_button_->isEnabled()); QVERIFY(!w.run_->isEnabled());
    w.retry(); QTRY_COMPARE(w.session_id_, 43); QVERIFY(!w.readonly_); QVERIFY(w.selected_.isEmpty());
    for (const auto &request : server.requests) if (request.path.endsWith("/runs")) {
      QCOMPARE(QJsonDocument::fromJson(request.body).object(), QJsonObject({{"dataset_id", "dataset-live"}}));
    }
  }
  void readonlyFramesRemainVisibleWithoutReloadLoop() {
    FixtureServer server; server.handler = [](const HttpRequest &) { return qMakePair(200, QByteArray("{}")); };
    TeachingWindow w; w.setAttribute(Qt::WA_DeleteOnClose, false); QString error; QVERIFY(w.api_.setBaseUrl(server.url(), error));
    w.bindSession(session(true)); w.dataset_="readonly-data"; w.setFrames({frame(9,"train"),frame(20,"validation")});
    QTest::qWait(150); QCOMPARE(w.frames_.size(),2); QVERIFY(!w.editing_);
    QVERIFY(!(w.frame_table_->item(0,0)->flags() & Qt::ItemIsUserCheckable));
    w.toggleCurrent(); QVERIFY(w.selected_.isEmpty());
    for (const auto &request : server.requests) QVERIFY(!request.path.endsWith("/frames"));
  }
  void frameIdsAreStableAndValidationCannotBeSelected() {
    FixtureServer server; server.handler = [](const HttpRequest &request) {
      if (request.path.endsWith("/selection")) return qMakePair(200, request.body);
      if (request.path.endsWith("/answers")) return qMakePair(200, QByteArray("[]"));
      if (request.path.endsWith("/image")) { QImage image(20, 20, QImage::Format_RGB32); image.fill(Qt::red); QByteArray png; QBuffer b(&png); b.open(QIODevice::WriteOnly); image.save(&b, "PNG"); return qMakePair(200, png); }
      return qMakePair(200, QByteArray("{}"));
    };
    TeachingWindow w; w.setAttribute(Qt::WA_DeleteOnClose, false); QString error; QVERIFY(w.api_.setBaseUrl(server.url(), error)); w.bindSession(session()); QTRY_VERIFY(w.editing_); w.applyCourse(course()); w.dataset_ = "dataset-a";
    w.state_["configuration"] = QJsonObject{{"valid", true}, {"model", "pinhole-radtan"}, {"board", course().value("board")}};
    w.setFrames({frame(9, "train"), frame(27, "validation"), frame(42, "excluded", false), frame(90, "train")});
    w.frame_table_->setCurrentCell(1, 1); w.toggleCurrent(); QVERIFY(w.selected_.isEmpty()); QVERIFY(!w.accept_->isEnabled());
    w.frame_table_->item(1, 0)->setCheckState(Qt::Checked); QVERIFY(w.selected_.isEmpty()); QCOMPARE(w.frame_table_->item(1, 0)->checkState(), Qt::Unchecked);
    w.frame_table_->setCurrentCell(0, 1); w.toggleCurrent(); QVERIFY(w.selected_.contains(9));
    w.frame_table_->setCurrentCell(3, 1); w.toggleCurrent(); QVERIFY(w.selected_.contains(90)); QCOMPARE(w.selected_.size(), 2); QVERIFY(w.run_->isEnabled());
    w.size_->setValue(.07); QVERIFY(!w.run_->isEnabled()); w.size_->setValue(.08); QVERIFY(w.run_->isEnabled());
    const QString screenshot = qEnvironmentVariable("KALIBR_TEACHING_SCREENSHOT");
    if (!screenshot.isEmpty()) { w.show(); w.resize(1380, 880); QTest::qWait(100); QVERIFY(w.grab().save(screenshot)); }
    w.saveSelection(false); QTRY_VERIFY(!w.busy_); QVERIFY(!w.dirty_);
    bool found = false; for (const auto &request : server.requests) if (request.path.endsWith("/workspace")) {
      const auto body = QJsonDocument::fromJson(request.body).object(); QCOMPARE(body.value("frame_ids").toArray(), QJsonArray({9, 90})); QCOMPARE(body.value("dataset_id").toString(), QString("dataset-a")); found = true;
    } QVERIFY(found);
    // Submitted sessions remain immutable even if a keyboard event calls a handler directly.
    w.renderSession(session(true)); const auto before = w.selected_; w.toggleCurrent(); QCOMPARE(w.selected_, before);
    QVERIFY(!w.run_->isEnabled()); QVERIFY(!w.configure_->isEnabled()); QVERIFY(!w.submit_->isEnabled()); QVERIFY(w.retry_->isEnabled());
  }
};
}
QTEST_MAIN(kalibr_teaching_cpp::TeachingModeTest)
#include "TeachingModeTest.moc"
