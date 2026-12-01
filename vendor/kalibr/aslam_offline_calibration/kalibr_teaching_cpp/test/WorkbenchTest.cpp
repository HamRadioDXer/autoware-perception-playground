#include "kalibr_teaching_cpp/MainWindow.hpp"
#include "kalibr_teaching_cpp/ThemeManager.hpp"
#include "kalibr_teaching_cpp/FastCalibYamlExporter.hpp"
#include "kalibr_teaching_cpp/widgets/SettingsDialog.hpp"
#include "TestBagFactory.hpp"
#include <QApplication>
#include <QAction>
#include <QFileInfo>
#include <QMessageBox>
#include <QMenu>
#include <QSignalSpy>
#include <QTest>
#include <QTemporaryDir>
#include <QJsonArray>
#include <QJsonObject>
#include <QJsonDocument>
#include <QCryptographicHash>
#include <QDateTime>
#include <QThread>
#include <QScreen>
#include <QTabBar>
#include <algorithm>
#include <cmath>
#include <sys/resource.h>

namespace kalibr_teaching_cpp {
class WorkbenchTest : public QObject {
  Q_OBJECT
private:
  static QByteArray readFile(const QString &path) { QFile f(path); f.open(QIODevice::ReadOnly); return f.readAll(); }
  void saveScreenshot(MainWindow &w, const QString &name) {
    QTest::qWait(100); // settle queued layouts before visual verification
    const QString dir=qEnvironmentVariable("KALIBR_ACCEPTANCE_DIR");
    if (!dir.isEmpty()) { QDir().mkpath(dir); QVERIFY(w.grab().save(dir+"/"+name+".png")); }
  }
private slots:
  void startupAndSettingsAreNonDestructive() {
    QTemporaryDir dir;
    AppSettings s=AppSettingsStore::defaults();
    s.target_yaml=dir.path()+"/user-board.yaml";
    const QByteArray original="# user-owned board, must not be rewritten\ntagRows: 7\ntagCols: 7\ntagSize: 0.08\ntagSpacing: 0.3\n";
    kalibr_test::writeFile(s.target_yaml,original); QVERIFY(AppSettingsStore::save(s));
    MainWindow w; w.show();
    for (const QString &theme : {QString(UiTheme::kWorkbench),QString(UiTheme::kLight),QString(UiTheme::kDarkIndustrial)}) {
      QVERIFY(!ThemeManager::stylesheetForTheme(theme).isEmpty());
      s.ui_theme=theme; QVERIFY(w.applySettings(s,false)); QCOMPARE(readFile(s.target_yaml),original);
    }
    s.ui_theme=UiTheme::kWorkbench; QVERIFY(w.applySettings(s,false));
    s.tag_size=.075; QVERIFY(w.applySettings(s,false)); QCOMPARE(readFile(s.target_yaml),original);
    for (const QSize size : {QSize(1280,720),QSize(1366,768),QSize(1920,1080)}) {
      w.resize(size); QTest::qWait(30); QCOMPARE(w.size(),size);
      QVERIFY(w.rect().contains(w.accept_btn_->mapTo(&w,QPoint(0,0))));
      QVERIFY(w.preview_->height()>=140);
      saveScreenshot(w,QString("empty-%1x%2").arg(size.width()).arg(size.height()));
    }
    QVERIFY(!w.accept_btn_->isEnabled()); QVERIFY(!w.calib_btn_->isEnabled()); QVERIFY(!w.stop_btn_->isEnabled());
    SettingsDialog settings(&w); settings.setSettings(s); settings.show(); QTest::qWait(30);
    QVERIFY(settings.height() <= QApplication::primaryScreen()->availableGeometry().height());
    QCOMPARE(readFile(s.target_yaml),original);
  }
  void lazyIndexSplitTimestampsAndCompressedMessages() {
    QTemporaryDir dir;
    for (bool compressed : {false,true}) {
      const QString bag=dir.path()+(compressed ? "/compressed" : "/raw");
      kalibr_test::makeBag(bag,12,compressed,true,true);
      RosbagIndex index; QVERIFY(index.open(bag.toStdString())); QVERIFY(index.loadTopic("/camera/image"));
      QCOMPARE(index.frameCount(),size_t(12));
      QVERIFY(index.frameAt(0).storage_file!=index.frameAt(11).storage_file);
      for (size_t i=0;i<12;++i) { QCOMPARE(index.frameAt(i).timestamp_nsec,uint64_t(1000000000)); QCOMPARE(index.decodeFrame(i).at<uint8_t>(0,0),uint8_t(i)); }
      index.setCancelCheck([]{ return true; }); QVERIFY(index.decodeFrame(0).empty());
    }
  }
  void compactNavigationAndStableActivity() {
    QCOMPARE(ThemeManager::paletteForTheme(UiTheme::kLight).color(QPalette::Highlight),QColor("#c2185b"));
    MainWindow w; w.show();
    auto *header=w.findChild<QFrame *>("header"); QVERIFY(header);
    auto *review=w.findChild<QPushButton *>("reviewPageButton"); QVERIFY(review);
    auto *report=w.findChild<QPushButton *>("reportPageButton"); QVERIFY(report);
    auto *side=w.findChild<QAction *>("toggleSidebarAction"); QVERIFY(side);
    auto *selected=w.findChild<QAction *>("toggleSelectionAction"); QVERIFY(selected);
    auto *log=w.findChild<QAction *>("toggleLogAction"); QVERIFY(log);
    auto *toolbar=w.findChild<QWidget *>("reviewToolbar"); QVERIFY(toolbar);
    const auto bounds=[&w](QWidget *widget) { return QRect(widget->mapTo(&w,QPoint()),widget->size()); };
    for (const QString &theme : {QString(UiTheme::kWorkbench),QString(UiTheme::kLight),QString(UiTheme::kDarkIndustrial)}) {
      w.settings_.ui_theme=theme; w.applyTheme();
      for (const QSize size : {QSize(1280,720),QSize(1366,768),QSize(1920,1080)}) {
        w.resize(size); QTest::qWait(30); QCOMPARE(w.size(),size);
        QCOMPARE(header->height(),54); QVERIFY(w.pages_->tabBar()->isHidden());
        QVERIFY(w.sidebar_->width()<=340);
        for (auto *button : {review,report,w.open_btn_,w.export_btn_,w.calib_btn_,w.stop_btn_,w.settings_btn_}) {
          QVERIFY(bounds(header).contains(bounds(button)));
          QVERIFY2(button->width()>=button->sizeHint().width(),qPrintable(button->objectName()));
        }
        QVERIFY(bounds(w.preview_).top()<=130);
        QVERIFY(std::abs(bounds(toolbar).top()-bounds(w.findChild<QLabel *>("inspectorTitle")).top())<=2);
        QCOMPARE(bounds(toolbar).top(),bounds(w.findChild<QLabel *>("selectionTitle")).top());
        const QRect image=bounds(w.preview_), seek=bounds(w.seek_);
        QCOMPARE(w.task_progress_->height(),3); QVERIFY(!w.task_progress_->isHidden());
        const QRect progress=bounds(w.task_progress_);
        w.worker_busy_=true; w.refreshActions(); QTest::qWait(30);
        QVERIFY(w.task_progress_->isActive()); QCOMPARE(bounds(w.task_progress_),progress);
        QVERIFY(!w.activity_->text().isEmpty()); QCOMPARE(bounds(w.preview_),image); QCOMPARE(bounds(w.seek_),seek);
        if (theme==UiTheme::kLight && size==QSize(1366,768)) saveScreenshot(w,"magenta-thin-progress-busy");
        w.worker_busy_=false; w.refreshActions(); QTest::qWait(30);
        QVERIFY(!w.task_progress_->isActive()); QCOMPARE(bounds(w.task_progress_),progress);
        QVERIFY(w.activity_->text().isEmpty()); QCOMPARE(bounds(w.preview_),image); QCOMPARE(bounds(w.seek_),seek);
        for (auto *bar : w.findChildren<QProgressBar *>()) QVERIFY(bar->maximum()>bar->minimum());
        saveScreenshot(w,QString("compact-%1-%2x%3").arg(theme).arg(size.width()).arg(size.height()));
      }
      QTest::mouseClick(report,Qt::LeftButton); QCOMPARE(w.pages_->currentIndex(),1);
      QVERIFY(report->isChecked()); QVERIFY(!review->isChecked()); QVERIFY(!selected->isEnabled());
      // Calibration also switches pages programmatically; navigation must follow.
      w.pages_->setCurrentIndex(0); QVERIFY(review->isChecked()); QVERIFY(!report->isChecked()); QVERIFY(selected->isEnabled());
      QTest::mouseClick(review,Qt::LeftButton); QVERIFY(review->isChecked());
      report->setFocus(); QTest::keyClick(report,Qt::Key_Space); QCOMPARE(w.pages_->currentIndex(),1);
      w.pages_->setCurrentIndex(0);
      side->trigger(); QVERIFY(w.sidebar_->isHidden()); side->trigger(); QVERIFY(!w.sidebar_->isHidden());
      selected->trigger(); QVERIFY(w.selection_panel_->isHidden()); selected->trigger(); QVERIFY(!w.selection_panel_->isHidden());
      log->trigger(); QVERIFY(!w.log_->isHidden()); log->trigger(); QVERIFY(w.log_->isHidden());
    }
    w.settings_.ui_theme=UiTheme::kWorkbench; w.applyTheme();
  }
  void thinProgressAnimationAndPlayback() {
    MainWindow w; w.settings_.ui_theme=UiTheme::kLight; w.applyTheme(); w.show();
    w.worker_busy_=true; w.refreshActions(); QTest::qWait(60);
    const auto first=w.task_progress_->grab().toImage();
    w.refreshActions(); QTest::qWait(80);
    const auto next=w.task_progress_->grab().toImage();
    QCOMPARE(first.size(),next.size()); QVERIFY(first!=next);
    // A playback interval remains active, rather than flashing on every frame.
    w.frame_count_=12; w.settings_.play_interval_ms=60000; w.setPlaying(true);
    w.worker_busy_=false; w.refreshActions();
    QVERIFY(w.task_progress_->isActive()); QVERIFY(w.activity_->text().contains("播放"));
    w.setPlaying(false); QVERIFY(!w.task_progress_->isActive()); QVERIFY(w.activity_->text().isEmpty());
    for (bool *flag : {&w.session_loading_,&w.exporting_,&w.calibrating_}) {
      *flag=true; w.refreshActions(); QVERIFY(w.task_progress_->isActive());
      *flag=false; w.refreshActions(); QVERIFY(!w.task_progress_->isActive());
    }
  }
  void reviewCoalescingSelectionUndoAndShortcuts() {
    QTemporaryDir dir; const QString bag=dir.path()+"/review"; kalibr_test::makeBag(bag);
    MainWindow w; w.settings_.auto_detect=false; w.show(); w.loadBag(bag);
    QTRY_VERIFY_WITH_TIMEOUT(!w.worker_busy_ && w.current_frame_,10000);
    QCOMPARE(w.frame_count_,quint64(12));
    // Synthetic successful observation tests selection only, not the detector.
    w.current_frame_->inspected=true; w.current_frame_->inspection.success=true;
    w.current_frame_->inspection.corner_count=12;
    w.current_frame_->inspection.pose.active_keys={"screen_center"};
    w.acceptCurrentFrame(); QCOMPARE(w.selection_.count(),size_t(1));
    QTRY_VERIFY_WITH_TIMEOUT(!w.worker_busy_,10000);
    const auto oldGeneration=w.generation_;
    QTimer::singleShot(0,[]{ if (auto *box=qobject_cast<QMessageBox *>(QApplication::activeModalWidget())) box->reject(); });
    w.loadBag(bag); QCOMPARE(w.selection_.count(),size_t(1)); QCOMPARE(w.generation_,oldGeneration);
    QVERIFY(!w.current_frame_->inspected); // previous detection never follows frame change
    w.selected_list_->item(0)->setSelected(true); w.removeSelected(); QCOMPARE(w.selection_.count(),size_t(0)); QCOMPARE(w.coverage_.coveredCount(),0);
    w.undoSelection(); QCOMPARE(w.selection_.count(),size_t(1));
    w.undoSelection(); QCOMPARE(w.selection_.count(),size_t(0));
    w.showFrame(2); w.showFrame(8); w.showFrame(5); w.showFrame(11);
    QTRY_VERIFY_WITH_TIMEOUT(!w.worker_busy_ && w.current_frame_,10000);
    QCOMPARE(w.current_frame_->index,size_t(11)); QCOMPARE(w.current_frame_->gray.at<uint8_t>(0,0),uint8_t(11));
    auto stale=std::make_shared<ReviewFrame>(*w.current_frame_); stale->generation=w.generation_-1; stale->index=3;
    w.onFrame(stale); QCOMPARE(w.current_frame_->index,size_t(11));
    w.bag_edit_->setFocus(); QTest::keyClick(w.bag_edit_,Qt::Key_Left); QCOMPARE(w.current_index_,size_t(11));
    w.preview_->setFocus(); QTest::keyClick(w.preview_,Qt::Key_Left);
    QTRY_VERIFY_WITH_TIMEOUT(!w.worker_busy_,10000); QCOMPARE(w.current_index_,size_t(10));
    auto *menu=w.findChild<QMenu *>("viewMenu"); QVERIFY(menu);
    menu->popup(w.mapToGlobal(QPoint(100,100))); QTest::qWait(10);
    QTest::keyClick(menu,Qt::Key_Right); QTest::qWait(30); QCOMPARE(w.current_index_,size_t(10));
    menu->hide(); w.preview_->setFocus();
    // An uninspected frame must run detection; a failed frame isn't accepted automatically.
    QTimer dismiss; bool warned=false;
    connect(&dismiss,&QTimer::timeout,this,[&]{ auto *box=qobject_cast<QMessageBox *>(QApplication::activeModalWidget()); if (box) { warned=true; box->reject(); } });
    dismiss.start(20); w.acceptCurrentFrame();
    QTRY_VERIFY_WITH_TIMEOUT(!w.worker_busy_,10000);
    QVERIFY(warned); QCOMPARE(w.selection_.count(),size_t(0)); dismiss.stop();
  }
  void reportRmsModelGuardAndStaleOutputs() {
    const auto rotated=reportRotation(QVector4D(0,0,-std::sqrt(.5),std::sqrt(.5))).rotatedVector(QVector3D(1,0,0));
    QVERIFY((rotated-QVector3D(0,1,0)).length()<1e-5f);
    CalibCameraReport cam; cam.reproj_errors={QVector2D(3,4),QVector2D(0,0)};
    QVERIFY(std::abs(CalibReportPanel::reprojectionRms(cam)-std::sqrt(12.5))<1e-8);
    cam.reproj_errors.clear(); QVERIFY(std::isnan(CalibReportPanel::reprojectionRms(cam)));
    QTemporaryDir dir;
    const QString chain=dir.path()+"/bag-camchain.yaml";
    const QByteArray fisheye="cam0:\n  camera_model: pinhole\n  distortion_model: equidistant\n  intrinsics: [1,2,3,4]\n  distortion_coeffs: [0,0,0,0]\n";
    kalibr_test::writeFile(chain,fisheye); QString error;
    QVERIFY(!FastCalibYamlExporter::exportFromCamchain(chain,dir.path()+"/fast.yaml",error));
    QVERIFY(!QFileInfo::exists(dir.path()+"/fast.yaml"));
    MainWindow w; w.run_bag_=dir.path()+"/bag"; w.run_elapsed_.start(); w.calibrating_=true;
    w.onCalibFinished(1,QProcess::NormalExit); QVERIFY(w.status_->text().contains("失败")); QVERIFY(w.result_text_->toPlainText().isEmpty());
    w.stopped_=true; w.onCalibFinished(0,QProcess::NormalExit); QVERIFY(w.status_->text().contains("停止"));
    const QFileInfo chainInfo(chain);
    w.old_chain_signature_=QByteArray::number(chainInfo.lastModified().toMSecsSinceEpoch())+':'+QByteArray::number(chainInfo.size())+':'+QCryptographicHash::hash(fisheye,QCryptographicHash::Sha256);
    w.stopped_=false; w.onCalibFinished(0,QProcess::NormalExit);
    QVERIFY(w.status_->text().contains("未生成"));
    const QString invalid=dir.path()+"/invalid.json";
    kalibr_test::writeFile(invalid,"{\"cameras\":[{\"reprojection\":{\"corners\":[[1,2]],\"errors\":[[null,0]],\"view_index\":[0]}}]}");
    CalibReportData data; QVERIFY(!CalibReportLoader::load(invalid,data,error));
  }
  void safeStopAndClose() {
    MainWindow w; w.show();
    w.calibrating_=true; w.stopped_=false; w.run_elapsed_.start();
    w.process_->start("/bin/sleep",{"20"});
    QTRY_VERIFY_WITH_TIMEOUT(w.process_->state()==QProcess::Running,3000);
    w.stopCalibration();
    QTRY_VERIFY_WITH_TIMEOUT(w.process_->state()==QProcess::NotRunning,6000);
    QVERIFY(w.stopped_); QVERIFY(!w.calibrating_);
    w.close(); QTRY_VERIFY_WITH_TIMEOUT(!w.isVisible(),5000);
    QVERIFY(!w.review_thread_.isRunning());
  }
  void realBagAcceptance() {
    const QString source=qEnvironmentVariable("KALIBR_REAL_BAG");
    const QString output=qEnvironmentVariable("KALIBR_ACCEPTANCE_DIR");
    if (source.isEmpty() || output.isEmpty()) QSKIP("Set KALIBR_REAL_BAG + KALIBR_ACCEPTANCE_DIR for read-only real-data acceptance");
    MainWindow w; w.settings_.auto_detect=false; w.resize(1366,768); w.show();
    QElapsedTimer elapsed; elapsed.start(); int heartbeats=0; QTimer heartbeat;
    connect(&heartbeat,&QTimer::timeout,this,[&]{ ++heartbeats; }); heartbeat.start(10);
    w.loadBag(source);
    QTRY_VERIFY_WITH_TIMEOUT(!w.worker_busy_ && w.current_frame_,30000);
    const auto index_ms=elapsed.elapsed();
    QVERIFY(w.frame_count_ >= 32);
    size_t valid=0;
    std::vector<qint64> detectionTimes;
    for (size_t j=0;j<64 && valid<32;++j) {
      const size_t frame = j<32 ? j*(w.frame_count_-1)/31
                               : ((j-32)*w.frame_count_/32 + w.frame_count_/64);
      w.showFrame(std::min(frame,size_t(w.frame_count_-1)),true);
      QTRY_VERIFY_WITH_TIMEOUT(!w.worker_busy_ && w.current_frame_,30000);
      detectionTimes.push_back(w.current_frame_->detect_ms);
      if (w.current_frame_->inspection.success) {
        w.acceptCurrentFrame(); ++valid;
        QTRY_VERIFY_WITH_TIMEOUT(!w.worker_busy_,30000);
      }
    }
    QVERIFY2(valid>=30,"Real dataset did not provide 30 valid observations");
    saveScreenshot(w,"review-real-1366x768");
    w.settings_.ui_theme=UiTheme::kLight; w.applyTheme(); saveScreenshot(w,"review-real-light-1366x768");
    w.settings_.ui_theme=UiTheme::kWorkbench; w.applyTheme();
    std::vector<qint64> cached;
    for (int i=0;i<44;++i) {
      elapsed.restart(); w.showFrame(i%3,false);
      QTRY_VERIFY_WITH_TIMEOUT(!w.worker_busy_,5000);
      if (i>=4) cached.push_back(elapsed.elapsed());
    }
    std::sort(cached.begin(),cached.end()); const auto p95=cached[size_t(.95*(cached.size()-1))];
    std::sort(detectionTimes.begin(),detectionTimes.end());
    qInfo("DETECTION p50_ms=%lld p95_ms=%lld (separate from cached frame switches)",detectionTimes[detectionTimes.size()/2],detectionTimes[size_t(.95*(detectionTimes.size()-1))]);
    struct rusage usage{}; getrusage(RUSAGE_SELF,&usage);
    qInfo("REAL frames=%llu valid=%zu index_and_first_frame_ms=%lld cached_switch_p95_ms=%lld max_rss_kib=%ld heartbeat=%d",
          static_cast<unsigned long long>(w.frame_count_),valid,index_ms,p95,usage.ru_maxrss,heartbeats);
    QVERIFY(p95<=200); QVERIFY(usage.ru_maxrss < 1024*1024);
    // Stream to a new, test-owned directory; never run the solver on the source Bag.
    const QString curated=output+"/acceptance_curated";
    QVERIFY(!QFileInfo::exists(curated));
    w.exporting_=true; w.worker_busy_=true;
    const auto selected=w.selection_;
    QMetaObject::invokeMethod(w.worker_,[&w,selected,curated]{ w.worker_->exportSelection(selected,curated,false,{}); },Qt::QueuedConnection);
    QTRY_VERIFY_WITH_TIMEOUT(!w.exporting_,120000);
    QVERIFY(QFileInfo::exists(curated+"/metadata.yaml"));
    if (!qEnvironmentVariableIsSet("KALIBR_RUN_SOLVER")) return;
    QVERIFY(!w.curated_topic_.isEmpty());
    QTimer confirm;
    connect(&confirm,&QTimer::timeout,this,[]{ if (auto *box=qobject_cast<QMessageBox *>(QApplication::activeModalWidget())) {
      if (auto *yes=box->button(QMessageBox::Yes)) yes->click();
      else box->reject();
    } });
    confirm.start(20); w.startCalibration(); confirm.stop(); QVERIFY(w.calibrating_);
    saveScreenshot(w,"calibration-running");
    QTRY_VERIFY_WITH_TIMEOUT(!w.calibrating_,1200000);
    QVERIFY2(w.status_->text().contains("完成"),qPrintable(w.output_tail_));
    QVERIFY(QFileInfo::exists(curated+"-report-data.json"));
    saveScreenshot(w,"report-overview");
    w.settings_.ui_theme=UiTheme::kLight; w.applyTheme(); saveScreenshot(w,"report-overview-light");
    w.settings_.ui_theme=UiTheme::kWorkbench; w.applyTheme();
    auto *tabs=w.report_->findChild<QTabWidget *>("reportTabs"); QVERIFY(tabs);
    tabs->setCurrentIndex(1); QTest::qWait(40); saveScreenshot(w,"report-errors");
    tabs->setCurrentIndex(2); QTest::qWait(40); saveScreenshot(w,"report-3d");
  }
  void existingReportVisuals() {
    const QString bag=qEnvironmentVariable("KALIBR_REPORT_BAG");
    if (bag.isEmpty()) QSKIP("Set KALIBR_REPORT_BAG for real report rendering checks");
    MainWindow w; w.resize(1366,768); w.show(); w.setCuratedBag(bag,false); w.loadReport(bag,w.settings_); w.pages_->setCurrentIndex(1);
    auto *tabs=w.report_->findChild<QTabWidget *>("reportTabs"); QVERIFY(tabs);
    saveScreenshot(w,"report-overview");
    w.settings_.ui_theme=UiTheme::kLight; w.applyTheme(); saveScreenshot(w,"report-overview-light");
    w.settings_.ui_theme=UiTheme::kWorkbench; w.applyTheme();
    QVERIFY(w.report_->findChild<QLabel *>("cameraSummary")->text().contains("内参"));
    for (int tab=1;tab<=2;++tab) {
      tabs->setCurrentIndex(tab); auto *combo=tabs->currentWidget()->findChild<QComboBox *>(); QVERIFY(combo);
      for (int i=0;i<combo->count();++i) { combo->setCurrentIndex(i); saveScreenshot(w,QString("report-tab%1-view%2").arg(tab).arg(i)); }
    }
  }
};
}

int main(int argc,char **argv) {
  QTemporaryDir config;
  qputenv("XDG_CONFIG_HOME",config.path().toUtf8());
  QCoreApplication::setAttribute(Qt::AA_EnableHighDpiScaling);
  QCoreApplication::setAttribute(Qt::AA_UseHighDpiPixmaps);
  QApplication app(argc,argv);
  QCoreApplication::setOrganizationName("kalibr-test"); QCoreApplication::setApplicationName("workbench");
  kalibr_teaching_cpp::WorkbenchTest test;
  return QTest::qExec(&test,argc,argv);
}
#include "WorkbenchTest.moc"
