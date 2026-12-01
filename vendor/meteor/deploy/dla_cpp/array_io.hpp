#pragma once
#include "common.hpp"
#include <zlib.h>

namespace md {
struct Array {
  std::string dtype;
  std::vector<int64_t> shape;
  std::vector<uint8_t> data;
  size_t count() const {
    size_t n = 1;
    for (auto d : shape) {
      require(d > 0, "Invalid array shape");
      n *= size_t(d);
    }
    return n;
  }
  float value(size_t i) const {
    require(i < count(), "Array index out of range");
    if (dtype == "|u1")
      return data[i];
    if (dtype == "<f2") {
      uint16_t h;
      std::memcpy(&h, data.data() + 2 * i, 2);
      return halfFloat(h);
    }
    if (dtype == "<f4") {
      float v;
      std::memcpy(&v, data.data() + 4 * i, 4);
      return v;
    }
    if (dtype == "<f8") {
      double v;
      std::memcpy(&v, data.data() + 8 * i, 8);
      return float(v);
    }
    if (dtype == "<i8") {
      int64_t v;
      std::memcpy(&v, data.data() + 8 * i, 8);
      return float(v);
    }
    if (dtype == "<i4") {
      int32_t v;
      std::memcpy(&v, data.data() + 4 * i, 4);
      return float(v);
    }
    throw std::runtime_error("Unsupported dtype: " + dtype);
  }
};
using Arrays = std::map<std::string, Array>;
inline uint16_t u16(const uint8_t *p) { return p[0] | (uint16_t(p[1]) << 8); }
inline uint32_t u32(const uint8_t *p) {
  return u16(p) | (uint32_t(u16(p + 2)) << 16);
}
inline std::vector<uint8_t> binary(const fs::path &p) {
  std::ifstream f(p, std::ios::binary | std::ios::ate);
  require(bool(f), "Cannot read: " + p.string());
  auto n = f.tellg();
  require(n >= 0, "File size failed");
  std::vector<uint8_t> b(static_cast<size_t>(n));
  f.seekg(0);
  f.read(reinterpret_cast<char *>(b.data()), b.size());
  require(bool(f), "Read failed: " + p.string());
  return b;
}
inline Array parseNpy(const std::vector<uint8_t> &b) {
  require(b.size() >= 12 && std::memcmp(b.data(), "\x93NUMPY", 6) == 0,
          "Invalid NPY magic");
  size_t start = b[6] == 1 ? 10 : 12,
         len = b[6] == 1 ? u16(b.data() + 8) : u32(b.data() + 8);
  require(start + len <= b.size(), "NPY header overflow");
  std::string h(reinterpret_cast<const char *>(b.data() + start), len);
  require(h.find("'fortran_order': False") != std::string::npos,
          "Only C-order NPY supported");
  auto dp = h.find("'descr':");
  require(dp != std::string::npos, "NPY dtype missing");
  auto q = h.find('\'', dp + 8), e = h.find('\'', q + 1);
  require(q != std::string::npos && e != std::string::npos,
          "NPY dtype malformed");
  Array a;
  a.dtype = h.substr(q + 1, e - q - 1);
  auto s = h.find("'shape':");
  require(s != std::string::npos, "NPY shape missing");
  auto x = h.find('(', s), y = h.find(')', x);
  require(x != std::string::npos && y != std::string::npos,
          "NPY shape malformed");
  std::string shape = h.substr(x + 1, y - x - 1);
  std::replace(shape.begin(), shape.end(), ',', ' ');
  std::istringstream si(shape);
  int64_t d;
  while (si >> d)
    a.shape.push_back(d);
  require(a.dtype == "|u1" || a.dtype == "<f2" || a.dtype == "<f4" ||
              a.dtype == "<f8" || a.dtype == "<i4" || a.dtype == "<i8",
          "Unsupported NPY dtype: " + a.dtype);
  size_t bytes = a.count() * size_t(a.dtype.back() - '0');
  require(bytes == b.size() - start - len, "NPY payload size mismatch");
  a.data.assign(b.begin() + start + len, b.end());
  return a;
}
inline Arrays loadNpz(const fs::path &p) {
  auto b = binary(p);
  require(b.size() >= 22, "Truncated NPZ");
  size_t end = b.size() - 22;
  size_t stop = b.size() > 65557 ? b.size() - 65557 : 0;
  while (u32(b.data() + end) != 0x06054b50) {
    require(end > stop, "NPZ directory missing");
    --end;
  }
  size_t n = u16(b.data() + end + 10), cd = u32(b.data() + end + 16);
  Arrays out;
  for (size_t k = 0; k < n; ++k) {
    require(cd + 46 <= b.size() && u32(b.data() + cd) == 0x02014b50,
            "Bad ZIP directory");
    auto method = u16(b.data() + cd + 10);
    size_t compressed = u32(b.data() + cd + 20),
           rawsize = u32(b.data() + cd + 24);
    size_t nl = u16(b.data() + cd + 28), el = u16(b.data() + cd + 30),
           cl = u16(b.data() + cd + 32), loc = u32(b.data() + cd + 42);
    require(cd + 46 + nl + el + cl <= b.size() && loc + 30 <= b.size(),
            "ZIP bounds failed");
    auto expectedCrc = u32(b.data() + cd + 16);
    std::string name(reinterpret_cast<const char *>(b.data() + cd + 46), nl);
    cd += 46 + nl + el + cl;
    require(u32(b.data() + loc) == 0x04034b50, "Bad ZIP local header");
    size_t off = loc + 30 + u16(b.data() + loc + 26) + u16(b.data() + loc + 28);
    require(off + compressed <= b.size(), "Truncated ZIP payload");
    std::vector<uint8_t> raw(rawsize);
    if (method == 0) {
      require(compressed == rawsize, "ZIP stored size mismatch");
      std::memcpy(raw.data(), b.data() + off, rawsize);
    } else if (method == 8) {
      z_stream z{};
      require(inflateInit2(&z, -MAX_WBITS) == Z_OK, "inflate init failed");
      z.next_in = b.data() + off;
      z.avail_in = compressed;
      z.next_out = raw.data();
      z.avail_out = rawsize;
      int status = inflate(&z, Z_FINISH);
      inflateEnd(&z);
      require(status == Z_STREAM_END && z.total_out == rawsize,
              "inflate failed");
    } else
      throw std::runtime_error("Unsupported ZIP method");
    require(crc32(0, raw.data(), raw.size()) == expectedCrc,
            "ZIP CRC mismatch: " + name);
    require(name.size() > 4 && name.substr(name.size() - 4) == ".npy",
            "Non-NPY member");
    require(out.emplace(name.substr(0, name.size() - 4), parseNpy(raw)).second,
            "Duplicate NPZ array");
  }
  return out;
}
inline void put16(std::ostream &f, uint16_t x) {
  char b[2] = {char(x), char(x >> 8)};
  f.write(b, 2);
}
inline void put32(std::ostream &f, uint32_t x) {
  put16(f, x);
  put16(f, x >> 16);
}
inline std::vector<uint8_t> npyHeader(const Array &a) {
  std::ostringstream s;
  s << "{'descr': '" << a.dtype << "', 'fortran_order': False, 'shape': (";
  for (auto d : a.shape)
    s << d << ", ";
  s << "), }";
  std::string h = s.str();
  h.append((64 - (10 + h.size() + 1) % 64) % 64, ' ');
  h += '\n';
  require(h.size() < 65536, "NPY header too large");
  std::vector<uint8_t> b = {0x93,
                            'N',
                            'U',
                            'M',
                            'P',
                            'Y',
                            1,
                            0,
                            uint8_t(h.size()),
                            uint8_t(h.size() >> 8)};
  b.insert(b.end(), h.begin(), h.end());
  return b;
}
inline void saveNpz(const fs::path &p, const Arrays &arrays) {
  struct Entry {
    std::string name;
    uint32_t crc, size, offset;
  };
  std::vector<Entry> entries;
  auto tmp = p.string() + ".tmp";
  std::ofstream f(tmp, std::ios::binary);
  require(bool(f), "Cannot create NPZ");
  for (auto &[name, a] : arrays) {
    auto h = npyHeader(a);
    auto crc = crc32(0, h.data(), h.size());
    crc = crc32(crc, a.data.data(), a.data.size());
    require(h.size() + a.data.size() < UINT32_MAX &&
                uint64_t(f.tellp()) < UINT32_MAX,
            "ZIP32 limit");
    Entry e{name + ".npy", uint32_t(crc), uint32_t(h.size() + a.data.size()),
            uint32_t(f.tellp())};
    put32(f, 0x04034b50);
    put16(f, 20);
    put16(f, 0);
    put16(f, 0);
    put16(f, 0);
    put16(f, 0);
    put32(f, e.crc);
    put32(f, e.size);
    put32(f, e.size);
    put16(f, e.name.size());
    put16(f, 0);
    f << e.name;
    f.write(reinterpret_cast<const char *>(h.data()), h.size());
    f.write(reinterpret_cast<const char *>(a.data.data()), a.data.size());
    entries.push_back(e);
  }
  uint32_t start = uint32_t(f.tellp());
  for (auto &e : entries) {
    put32(f, 0x02014b50);
    put16(f, 20);
    put16(f, 20);
    put16(f, 0);
    put16(f, 0);
    put16(f, 0);
    put16(f, 0);
    put32(f, e.crc);
    put32(f, e.size);
    put32(f, e.size);
    put16(f, e.name.size());
    put16(f, 0);
    put16(f, 0);
    put16(f, 0);
    put16(f, 0);
    put32(f, 0);
    put32(f, e.offset);
    f << e.name;
  }
  uint32_t length = uint32_t(f.tellp()) - start;
  put32(f, 0x06054b50);
  put16(f, 0);
  put16(f, 0);
  put16(f, entries.size());
  put16(f, entries.size());
  put32(f, length);
  put32(f, start);
  put16(f, 0);
  f.close();
  require(bool(f), "NPZ write failed");
  fs::rename(tmp, p);
}
} // namespace md
