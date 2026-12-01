#pragma once

#include <atomic>
#include <cerrno>
#include <cstring>
#include <filesystem>
#include <string>
#include <system_error>

#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace teaching_sensor_agent
{

inline bool atomic_write_snapshot(
  const std::filesystem::path & destination, const std::string & content, std::string & error)
{
  if (destination.empty() || destination.filename().empty()) {
    error = "snapshot destination must name a file";
    return false;
  }

  std::error_code filesystem_error;
  const auto parent = destination.parent_path().empty() ? std::filesystem::path(".") :
    destination.parent_path();
  std::filesystem::create_directories(parent, filesystem_error);
  if (filesystem_error) {
    error = "cannot create snapshot directory: " + filesystem_error.message();
    return false;
  }

  static std::atomic<uint64_t> sequence{0U};
  auto temporary = destination;
  temporary += ".tmp." + std::to_string(::getpid()) + "." +
    std::to_string(sequence.fetch_add(1U));
  const int descriptor = ::open(
    temporary.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, S_IRUSR | S_IWUSR | S_IRGRP);
  if (descriptor < 0) {
    error = "cannot create temporary snapshot: " + std::string(std::strerror(errno));
    return false;
  }

  bool success = true;
  std::size_t offset = 0U;
  while (offset < content.size()) {
    const auto written = ::write(descriptor, content.data() + offset, content.size() - offset);
    if (written < 0) {
      if (errno == EINTR) {
        continue;
      }
      error = "cannot write temporary snapshot: " + std::string(std::strerror(errno));
      success = false;
      break;
    }
    offset += static_cast<std::size_t>(written);
  }
  if (success && ::fsync(descriptor) != 0) {
    error = "cannot sync temporary snapshot: " + std::string(std::strerror(errno));
    success = false;
  }
  if (::close(descriptor) != 0 && success) {
    error = "cannot close temporary snapshot: " + std::string(std::strerror(errno));
    success = false;
  }
  if (success && ::rename(temporary.c_str(), destination.c_str()) != 0) {
    error = "cannot replace snapshot: " + std::string(std::strerror(errno));
    success = false;
  }
  if (!success) {
    ::unlink(temporary.c_str());
    return false;
  }

  const int directory = ::open(parent.c_str(), O_RDONLY | O_DIRECTORY | O_CLOEXEC);
  if (directory >= 0) {
    (void)::fsync(directory);
    (void)::close(directory);
  }
  return true;
}

}  // namespace teaching_sensor_agent
