#include "teaching_sensor_agent/auxiliary_checks.hpp"

#include <gtest/gtest.h>

TEST(AuxiliaryChecks, RemovesOnlyCidrPrefix)
{
  EXPECT_EQ(teaching_sensor_agent::address_without_prefix("192.168.10.10/24"), "192.168.10.10");
  EXPECT_EQ(teaching_sensor_agent::address_without_prefix("2001:db8::1/64"), "2001:db8::1");
  EXPECT_EQ(teaching_sensor_agent::address_without_prefix("127.0.0.1"), "127.0.0.1");
}

TEST(AuxiliaryChecks, SerialProbeUsesMetadataWithoutOpeningDevice)
{
  const auto result = teaching_sensor_agent::probe_serial_stat_only("/dev/null");
  EXPECT_TRUE(result.pass);
  EXPECT_NE(result.detail.find("probe_mode=stat_only"), std::string::npos);
  EXPECT_NE(result.detail.find("character_device=true"), std::string::npos);
}

TEST(AuxiliaryChecks, MissingSerialDeviceFailsClosed)
{
  const auto result = teaching_sensor_agent::probe_serial_stat_only(
    "/tmp/teaching_sensor_agent/definitely_missing_serial_device");
  EXPECT_FALSE(result.pass);
  EXPECT_NE(result.detail.find("stat failed"), std::string::npos);
}
