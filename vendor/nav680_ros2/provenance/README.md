# NAV680 teaching copy

Source: `/home/jetson/aw_driver/NAV680_ros2`

The source was copied without `build`, `install`, or `log`. The original source
is not modified. `SOURCE_SHA256SUMS.txt` records the imported files.

Teaching changes:

- serial device and baud rate are supplied at runtime by the platform;
- failure to enable the optional FTDI low-latency ioctl is non-fatal;
- serial open failure exits as an error;
- `nav_adapter` converts `/nav680_data` into standard ROS 2 IMU and NavSatFix
  topics used by EXP01.

Conversion follows the units documented in the vendor header: latitude and
longitude use `1e-7 degree`, height uses millimetres, Euler angles and angular
rates use degrees, and acceleration uses `g`. The vendor packet provides no
covariance, so the standard messages mark covariance unknown.
