#include <gtest/gtest.h>
#include "teaching_sensor_agent/interface_diagnostics.hpp"
using namespace teaching_sensor_agent;
using Status = diagnostic_msgs::msg::DiagnosticStatus;

TEST(InterfaceDiagnostics, RequiresActualFreshMatchingMessages)
{
  InterfaceDiagnostics monitor;
  AuxiliaryCheck config{"lo", "127.0.0.1", true, false, {}, "UNKNOWN", "/test/interfaces", "network/lo"};
  const auto now = InterfaceDiagnostics::Clock::now();
  EXPECT_EQ(monitor.evaluate(config, now, 100000000000LL, 1000).quality, "UNKNOWN");
  diagnostic_msgs::msg::DiagnosticArray message;
  message.header.stamp.sec = 100;
  Status status;
  status.name = config.diagnostic_name; status.hardware_id = config.id; status.level = Status::OK;
  diagnostic_msgs::msg::KeyValue expected;
  expected.key = "expected"; expected.value = config.expected;
  status.values.push_back(expected);
  message.status.push_back(status);
  monitor.receive(message, now);
  EXPECT_TRUE(monitor.evaluate(config, now, 100000000000LL, 1000).pass);
  EXPECT_EQ(monitor.evaluate(config, now + std::chrono::seconds(2), 102000000000LL, 1000).quality, "UNKNOWN");
  // Republishing an old header does not revive stale evidence.
  monitor.receive(message, now + std::chrono::seconds(2));
  EXPECT_FALSE(monitor.evaluate(config, now + std::chrono::seconds(2), 102000000000LL, 1000).pass);
  EXPECT_FALSE(monitor.evaluate(config, now, 98000000000LL, 1000).pass);
}

TEST(InterfaceDiagnostics, PropagatesFailuresAndRejectsAmbiguousIdentity)
{
  InterfaceDiagnostics monitor;
  AuxiliaryCheck config{"/dev/ttyS0", "stat_only", true, false, {}, "UNKNOWN", "/diag", "serial/ttyS0"};
  auto now = InterfaceDiagnostics::Clock::now();
  diagnostic_msgs::msg::DiagnosticArray message;
  message.header.stamp.sec = 100;
  Status status; status.name = config.diagnostic_name; status.hardware_id = config.id;
  diagnostic_msgs::msg::KeyValue expected;
  expected.key = "expected"; expected.value = config.expected;
  status.values.push_back(expected);
  message.status.push_back(status);
  for (auto level : {Status::OK, Status::WARN, Status::ERROR, Status::STALE}) {
    message.status[0].level = level;
    monitor.receive(message, now);
    auto result = monitor.evaluate(config, now, 100000000000LL, 1000);
    EXPECT_EQ(result.pass, level == Status::OK);
    if (level == Status::ERROR) {EXPECT_EQ(result.quality, "FAIL");}
    if (level == Status::STALE) {EXPECT_EQ(result.quality, "UNKNOWN");}
  }
  message.status[0].level = Status::OK;
  message.status[0].hardware_id = "different-device";
  monitor.receive(message, now);
  EXPECT_EQ(monitor.evaluate(config, now, 100000000000LL, 1000).quality, "UNKNOWN");
  message.status[0].hardware_id = config.id;
  message.status[0].values[0].value = "wrong expectation";
  monitor.receive(message, now);
  EXPECT_EQ(monitor.evaluate(config, now, 100000000000LL, 1000).quality, "UNKNOWN");
  message.status[0].values[0].value = config.expected;
  message.status.push_back(message.status[0]);
  monitor.receive(message, now);
  EXPECT_EQ(monitor.evaluate(config, now, 100000000000LL, 1000).quality, "UNKNOWN");
}
