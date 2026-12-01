#pragma once

#include <cerrno>
#include <cstring>
#include <string>
#include "teaching_sensor_agent/interface_status.hpp"

#include <sys/stat.h>
#include <unistd.h>

namespace teaching_sensor_agent
{

inline std::string address_without_prefix(const std::string & address)
{
  const auto slash = address.find('/');
  return slash == std::string::npos ? address : address.substr(0U, slash);
}

inline AuxiliaryCheck probe_serial_stat_only(
  const std::string & device, const bool required = true)
{
  AuxiliaryCheck result;
  result.id = device;
  result.expected = "stat_only";
  result.required = required;
  struct stat metadata {};
  if (::stat(device.c_str(), &metadata) != 0) {
    result.detail = "stat failed: " + std::string(std::strerror(errno));
    return result;
  }
  const bool readable = ::access(device.c_str(), R_OK) == 0;
  const bool writable = ::access(device.c_str(), W_OK) == 0;
  result.pass = readable && S_ISCHR(metadata.st_mode);
  result.detail = std::string("exists=true readable=") + (readable ? "true" : "false") +
    " writable=" + (writable ? "true" : "false") +
    " character_device=" + (S_ISCHR(metadata.st_mode) ? "true" : "false") +
    " probe_mode=stat_only (device was not opened)";
  return result;
}

}  // namespace teaching_sensor_agent
