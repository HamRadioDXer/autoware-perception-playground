# Teaching-platform RoboSense driver workspace

The deployed workspace is `/home/jetson/teaching-platform/vendor/robosense_lidar`.
It is a separately built copy of `/home/jetson/aw_driver/robosense_lidar/src`;
the original source, configuration, build and install trees are not modified.

Student foreground launch:

```bash
cd /home/jetson/teaching-platform/vendor/robosense_lidar
./start_driver.sh foreground
```

For unattended acceptance runs:

```bash
./start_driver.sh background
./stop_driver.sh
```

The node publishes `/rslidar_points`. The platform preview bridge waits for the
topic and reconnects automatically. `SOURCE_SHA256SUMS`, `COPY_SHA256SUMS` and
`SOURCE_INFO` record the copied source identity. Build and runtime logs remain
inside this workspace.

Both launch modes set `ROS_LOCALHOST_ONLY=1` by default.  The LiDAR topic stays
inside the teaching host; students view it through the authenticated web page.
