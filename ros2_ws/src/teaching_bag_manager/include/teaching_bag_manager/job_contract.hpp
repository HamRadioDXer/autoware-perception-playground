#pragma once

#include "teaching_bag_manager/dataset_policy.hpp"

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <cmath>
#include <cstring>
#include <filesystem>
#include <set>
#include <string>
#include <vector>

#include <fcntl.h>
#include <nlohmann/json.hpp>
#include <sys/stat.h>
#include <unistd.h>

namespace teaching_bag_manager
{

struct JobRequest
{
  std::string job_id;
  uint32_t duration_sec{0U};
  std::filesystem::path output_path;
  std::vector<std::string> topics;
};

inline bool is_strict_descendant(
  const std::filesystem::path & root, const std::filesystem::path & candidate,
  std::filesystem::path & resolved, std::string & error)
{
  if (!root.is_absolute() || !candidate.is_absolute()) {
    error = "root and candidate paths must be absolute";
    return false;
  }
  std::error_code filesystem_error;
  const auto canonical_root = std::filesystem::weakly_canonical(root, filesystem_error);
  if (filesystem_error) {
    error = "allowed_output_root cannot be resolved: " + filesystem_error.message();
    return false;
  }
  resolved = std::filesystem::weakly_canonical(candidate, filesystem_error);
  if (filesystem_error) {
    error = "output_path cannot be resolved: " + filesystem_error.message();
    return false;
  }
  auto root_iterator = canonical_root.begin();
  auto path_iterator = resolved.begin();
  while (root_iterator != canonical_root.end() && path_iterator != resolved.end() &&
    *root_iterator == *path_iterator)
  {
    ++root_iterator;
    ++path_iterator;
  }
  if (root_iterator != canonical_root.end() || path_iterator == resolved.end()) {
    error = "output_path must be a strict descendant of allowed_output_root";
    return false;
  }
  return true;
}

inline bool exact_topic_set(
  const std::vector<std::string> & requested, const std::vector<std::string> & fixed)
{
  const std::set<std::string> requested_set(requested.begin(), requested.end());
  const std::set<std::string> fixed_set(fixed.begin(), fixed.end());
  return requested.size() == fixed.size() && requested_set.size() == requested.size() &&
         requested_set == fixed_set;
}

inline bool parse_job_request(
  const std::string & text, const std::string & filename_job_id,
  const std::vector<std::string> & fixed_topics,
  const std::vector<uint32_t> & allowed_durations_sec, uint32_t max_duration_sec,
  const std::filesystem::path & allowed_output_root, JobRequest & parsed, std::string & error)
{
  try {
    const auto request = nlohmann::json::parse(text);
    if (!request.is_object() || request.value("schema_version", 0) != 1) {
      error = "request schema_version must equal 1";
      return false;
    }
    if (!request.contains("job_id") || !request["job_id"].is_string() ||
      request["job_id"].get<std::string>() != filename_job_id ||
      !is_valid_dataset_name(filename_job_id))
    {
      error = "job_id is invalid or does not match request filename";
      return false;
    }
    if (request.value("storage_id", std::string{}) != "mcap" ||
      !request.contains("read_only") || !request["read_only"].is_boolean() ||
      !request["read_only"].get<bool>())
    {
      error = "only read_only=true MCAP requests are accepted";
      return false;
    }
    if (!request.contains("duration_sec") || !request["duration_sec"].is_number()) {
      error = "duration_sec must be numeric";
      return false;
    }
    const auto requested_duration = request["duration_sec"].get<double>();
    if (!std::isfinite(requested_duration) || requested_duration <= 0.0 ||
      std::floor(requested_duration) != requested_duration ||
      requested_duration > static_cast<double>(max_duration_sec))
    {
      error = "duration_sec is outside the controlled integral range";
      return false;
    }
    const auto duration = static_cast<uint32_t>(requested_duration);
    if (std::find(allowed_durations_sec.begin(), allowed_durations_sec.end(), duration) ==
      allowed_durations_sec.end())
    {
      error = "duration_sec is not in allowed_durations_sec";
      return false;
    }
    if (!request.contains("topics") || !request["topics"].is_array()) {
      error = "topics must contain the complete fixed allowlist";
      return false;
    }
    std::vector<std::string> requested_topics;
    try {
      requested_topics = request["topics"].get<std::vector<std::string>>();
    } catch (const std::exception &) {
      error = "topics must be an array of strings";
      return false;
    }
    if (!exact_topic_set(requested_topics, fixed_topics)) {
      error = "topics must exactly equal the fixed topic set; additions/removals are forbidden";
      return false;
    }
    if (!request.contains("output_path") || !request["output_path"].is_string()) {
      error = "output_path must be an absolute path";
      return false;
    }
    std::filesystem::path resolved;
    if (!is_strict_descendant(
        allowed_output_root, request["output_path"].get<std::string>(), resolved, error))
    {
      return false;
    }
    parsed.job_id = filename_job_id;
    parsed.duration_sec = duration;
    parsed.output_path = std::move(resolved);
    parsed.topics = std::move(requested_topics);
    return true;
  } catch (const nlohmann::json::exception & exception) {
    error = "invalid JSON request: " + std::string(exception.what());
    return false;
  }
}

inline bool atomic_write_json(
  const std::filesystem::path & destination, const std::string & text, std::string & error)
{
  if (destination.empty() || destination.filename().empty()) {
    error = "result path must name a file";
    return false;
  }
  std::error_code filesystem_error;
  const auto parent = destination.parent_path().empty() ? std::filesystem::path(".") :
    destination.parent_path();
  std::filesystem::create_directories(parent, filesystem_error);
  if (filesystem_error) {
    error = "cannot create result directory: " + filesystem_error.message();
    return false;
  }
  static std::atomic<uint64_t> sequence{0U};
  auto temporary = destination;
  temporary += ".tmp." + std::to_string(::getpid()) + "." +
    std::to_string(sequence.fetch_add(1U));
  const int descriptor = ::open(
    temporary.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, S_IRUSR | S_IWUSR | S_IRGRP);
  if (descriptor < 0) {
    error = "cannot create temporary result: " + std::string(std::strerror(errno));
    return false;
  }
  bool success = true;
  std::size_t offset = 0U;
  while (offset < text.size()) {
    const auto written = ::write(descriptor, text.data() + offset, text.size() - offset);
    if (written < 0) {
      if (errno == EINTR) {
        continue;
      }
      error = "cannot write temporary result: " + std::string(std::strerror(errno));
      success = false;
      break;
    }
    offset += static_cast<std::size_t>(written);
  }
  if (success && ::fsync(descriptor) != 0) {
    error = "cannot sync temporary result: " + std::string(std::strerror(errno));
    success = false;
  }
  if (::close(descriptor) != 0 && success) {
    error = "cannot close temporary result: " + std::string(std::strerror(errno));
    success = false;
  }
  if (success && ::rename(temporary.c_str(), destination.c_str()) != 0) {
    error = "cannot replace result: " + std::string(std::strerror(errno));
    success = false;
  }
  if (!success) {
    (void)::unlink(temporary.c_str());
    return false;
  }
  const int directory = ::open(parent.c_str(), O_RDONLY | O_DIRECTORY | O_CLOEXEC);
  if (directory >= 0) {
    (void)::fsync(directory);
    (void)::close(directory);
  }
  return true;
}

}  // namespace teaching_bag_manager
