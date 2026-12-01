#include "teaching_sensor_agent/atomic_snapshot.hpp"

#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>

#include <gtest/gtest.h>
#include <unistd.h>

TEST(AtomicSnapshot, CreatesParentAndPublishesCompleteDocument)
{
  const auto root = std::filesystem::temp_directory_path() /
    ("teaching_snapshot_test_" + std::to_string(::getpid()));
  const auto target = root / "nested" / "status.json";
  std::error_code ignored;
  std::filesystem::remove_all(root, ignored);

  std::string error;
  ASSERT_TRUE(teaching_sensor_agent::atomic_write_snapshot(target, "{\"schema\":1}\n", error)) << error;
  std::ifstream input(target);
  const std::string content{
    std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
  EXPECT_EQ(content, "{\"schema\":1}\n");

  ASSERT_TRUE(teaching_sensor_agent::atomic_write_snapshot(target, "{\"schema\":2}\n", error)) << error;
  std::ifstream replaced(target);
  const std::string replacement{
    std::istreambuf_iterator<char>(replaced), std::istreambuf_iterator<char>()};
  EXPECT_EQ(replacement, "{\"schema\":2}\n");
  std::filesystem::remove_all(root, ignored);
}

TEST(AtomicSnapshot, RejectsDestinationWithoutFilename)
{
  std::string error;
  EXPECT_FALSE(teaching_sensor_agent::atomic_write_snapshot({}, "{}", error));
  EXPECT_FALSE(error.empty());
}
