# EXP01 NAV680 integration

The teaching platform owns an isolated source copy at
`vendor/nav680_ros2`. The original `/home/jetson/aw_driver/NAV680_ros2`
directory is not used at runtime and is not modified.

## Runtime configuration

The Orin deployment reads these values from `/home/jetson/teaching-platform/.env`:

```bash
ATP_START_NAV680=true
APP_NAV680_SERIAL_PORT=/dev/ttyUSB0
APP_NAV680_BAUD_RATE=460800
```

After changing the USB serial number, restart the platform:

```bash
cd /home/jetson/teaching-platform
./manage.sh stop
./manage.sh start
```

The one serial setting is passed to the NAV680 driver, the ROS2 I/O diagnostic
bridge, and the EXP01 backend expectation. No source edit or rebuild is needed.

## Topics

- `/nav680_data`: original `nav680_ros2/msg/Nav` packet.
- `/sensing/imu/imu_data`: standard `sensor_msgs/msg/Imu`.
- `/rtk_nav_fix_data`: standard `sensor_msgs/msg/NavSatFix`.

The adapter converts documented packet units. GNSS can be online while reporting
`STATUS_NO_FIX`; this distinguishes a working serial/data path from a valid
satellite position.

## Build

```bash
cd /home/jetson/teaching-platform/vendor/nav680_ros2
source /opt/ros/humble/setup.bash
colcon --log-base log build --base-paths src --build-base build \
  --install-base install --packages-select nav680_ros2 --executor sequential
```
