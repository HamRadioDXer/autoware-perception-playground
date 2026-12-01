#include "teaching_bag_manager/job_contract.hpp"

#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

#include <gtest/gtest.h>
#include <nlohmann/json.hpp>
#include <unistd.h>

namespace
{

const std::vector<std::string> kTopics = {
  "/camera0/image_raw", "/camera1/image_raw", "/camera2/image_raw", "/camera3/image_raw",
  "/camera4/image_raw", "/camera5/image_raw",
  "/sensing/lidar/top/concatenated/pointcloud", "/sensing/imu/imu_data",
  "/rtk_nav_fix_data", "/from_can_bus", "/tf", "/tf_static"};

nlohmann::json valid_request(const std::filesystem::path & output)
{
  return {
    {"schema_version", 1}, {"job_id", "abc123"}, {"duration_sec", 10},
    {"storage_id", "mcap"}, {"output_path", output.string()}, {"topics", kTopics},
    {"read_only", true}};
}

}  // namespace

TEST(JobContract, AcceptsBackendContractWithCompleteFixedTopicSet)
{
  const auto root = std::filesystem::temp_directory_path() /
    ("teaching_job_policy_" + std::to_string(::getpid()));
  std::filesystem::create_directories(root);
  teaching_bag_manager::JobRequest parsed;
  std::string error;
  EXPECT_TRUE(teaching_bag_manager::parse_job_request(
      valid_request(root / "session" / "capture").dump(), "abc123", kTopics,
      {10U, 15U, 20U, 30U}, 300U, root, parsed, error)) << error;
  EXPECT_EQ(parsed.duration_sec, 10U);
  EXPECT_EQ(parsed.topics.size(), 12U);
}

TEST(JobContract, RejectsMissingOrExtraTopics)
{
  const auto root = std::filesystem::temp_directory_path() / "teaching_job_topics";
  teaching_bag_manager::JobRequest parsed;
  std::string error;
  auto missing = valid_request(root / "capture");
  missing["topics"].erase(missing["topics"].begin());
  EXPECT_FALSE(teaching_bag_manager::parse_job_request(
      missing.dump(), "abc123", kTopics, {10U}, 300U, root, parsed, error));
  auto extra = valid_request(root / "capture");
  extra["topics"].push_back("/student/arbitrary_topic");
  EXPECT_FALSE(teaching_bag_manager::parse_job_request(
      extra.dump(), "abc123", kTopics, {10U}, 300U, root, parsed, error));
}

TEST(JobContract, RejectsTraversalSchemaDurationAndJobMismatch)
{
  const auto root = std::filesystem::temp_directory_path() / "teaching_job_reject";
  teaching_bag_manager::JobRequest parsed;
  std::string error;
  auto traversal = valid_request(root / ".." / "escaped");
  EXPECT_FALSE(teaching_bag_manager::parse_job_request(
      traversal.dump(), "abc123", kTopics, {10U}, 300U, root, parsed, error));
  auto bad_schema = valid_request(root / "capture");
  bad_schema["schema_version"] = 2;
  EXPECT_FALSE(teaching_bag_manager::parse_job_request(
      bad_schema.dump(), "abc123", kTopics, {10U}, 300U, root, parsed, error));
  auto bad_duration = valid_request(root / "capture");
  bad_duration["duration_sec"] = 11;
  EXPECT_FALSE(teaching_bag_manager::parse_job_request(
      bad_duration.dump(), "abc123", kTopics, {10U}, 300U, root, parsed, error));
  EXPECT_FALSE(teaching_bag_manager::parse_job_request(
      valid_request(root / "capture").dump(), "different", kTopics, {10U}, 300U, root,
      parsed, error));
}

TEST(JobContract, AtomicallyReplacesCompleteResult)
{
  const auto root = std::filesystem::temp_directory_path() /
    ("teaching_job_atomic_" + std::to_string(::getpid()));
  const auto result = root / "results" / "abc123.result.json";
  std::error_code ignored;
  std::filesystem::remove_all(root, ignored);
  std::string error;
  ASSERT_TRUE(teaching_bag_manager::atomic_write_json(result, "{\"status\":\"RUNNING\"}\n", error));
  ASSERT_TRUE(teaching_bag_manager::atomic_write_json(result, "{\"status\":\"COMPLETED\"}\n", error));
  std::ifstream input(result);
  const std::string value{std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
  EXPECT_EQ(value, "{\"status\":\"COMPLETED\"}\n");
  std::filesystem::remove_all(root, ignored);
}
