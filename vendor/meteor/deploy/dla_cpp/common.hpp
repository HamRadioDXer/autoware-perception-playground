#pragma once
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fcntl.h>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <nlohmann/json.hpp>
#include <openssl/evp.h>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

namespace md {
using Json = nlohmann::json;
namespace fs = std::filesystem;
inline void require(bool ok, const std::string &why) {
  if (!ok)
    throw std::runtime_error(why);
}
inline double now() {
  return std::chrono::duration<double>(
             std::chrono::steady_clock::now().time_since_epoch())
      .count();
}
inline std::string readText(const fs::path &p) {
  std::ifstream f(p);
  require(bool(f), "Cannot read: " + p.string());
  return {std::istreambuf_iterator<char>(f), {}};
}
inline Json readJson(const fs::path &p) { return Json::parse(readText(p)); }
inline void writeJson(const fs::path &p, const Json &value) {
  auto tmp = p.string() + ".tmp";
  {
    std::ofstream f(tmp);
    f << value.dump(2) << '\n';
    f.close();
    require(bool(f), "Write failed: " + tmp);
  }
  fs::rename(tmp, p);
}
inline std::string sha256(const fs::path &p) {
  std::ifstream f(p, std::ios::binary);
  require(bool(f), "Cannot hash: " + p.string());
  auto *ctx = EVP_MD_CTX_new();
  require(ctx != nullptr, "EVP allocation failed");
  EVP_DigestInit_ex(ctx, EVP_sha256(), nullptr);
  std::array<char, 65536> buf{};
  while (f) {
    f.read(buf.data(), buf.size());
    EVP_DigestUpdate(ctx, buf.data(), f.gcount());
  }
  require(f.eof(), "Hash read failed: " + p.string());
  unsigned char digest[EVP_MAX_MD_SIZE];
  unsigned int n = 0;
  EVP_DigestFinal_ex(ctx, digest, &n);
  EVP_MD_CTX_free(ctx);
  std::ostringstream s;
  s << std::hex << std::setfill('0');
  for (unsigned i = 0; i < n; ++i)
    s << std::setw(2) << unsigned(digest[i]);
  return s.str();
}
inline std::string stamp() {
  auto t = std::chrono::system_clock::now();
  auto tt = std::chrono::system_clock::to_time_t(t);
  std::tm tm{};
  gmtime_r(&tt, &tm);
  char b[40];
  strftime(b, sizeof b, "%Y%m%dT%H%M%S", &tm);
  auto ns =
      std::chrono::duration_cast<std::chrono::nanoseconds>(t.time_since_epoch())
          .count() %
      1000000000;
  return std::string(b) + "_" + std::to_string(ns) + "Z";
}
inline std::string runRead(const std::vector<std::string> &args) {
  int pp[2];
  require(pipe2(pp, O_CLOEXEC) == 0, "pipe failed");
  // Build argv before fork: the application may own background threads.
  std::vector<char *> av;
  for (auto &s : args)
    av.push_back(const_cast<char *>(s.c_str()));
  av.push_back(nullptr);
  pid_t pid = fork();
  require(pid >= 0, "fork failed");
  if (!pid) {
    dup2(pp[1], STDOUT_FILENO);
    close(pp[0]);
    close(pp[1]);
    execvp(av[0], av.data());
    _exit(127);
  }
  close(pp[1]);
  std::string out;
  char b[8192];
  ssize_t n;
  while ((n = read(pp[0], b, sizeof b)) > 0)
    out.append(b, n);
  close(pp[0]);
  int st = 0;
  while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {
  }
  require(WIFEXITED(st) && WEXITSTATUS(st) == 0, "Command failed: " + args[0]);
  return out;
}
inline double percentile(std::vector<double> v, double q) {
  require(!v.empty(), "Empty timing samples");
  std::sort(v.begin(), v.end());
  double i = (v.size() - 1) * q;
  size_t a = size_t(i), b = std::min(a + 1, v.size() - 1);
  return v[a] + (v[b] - v[a]) * (i - a);
}
inline float halfFloat(uint16_t h) {
  unsigned e = (h >> 10) & 31, m = h & 1023;
  float v = e == 0    ? std::ldexp(float(m), -24)
            : e == 31 ? (m ? NAN : INFINITY)
                      : std::ldexp(float(m | 1024), int(e) - 25);
  return h & 32768 ? -v : v;
}
inline std::string numbered(size_t n) {
  std::ostringstream s;
  s << std::setfill('0') << std::setw(4) << n;
  return s.str();
}
} // namespace md
