#include <cmath>
#include <memory>

#include "geometry_msgs/msg/quaternion.hpp"
#include "nav680_ros2/msg/nav.hpp"
#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/imu.hpp"
#include "sensor_msgs/msg/nav_sat_fix.hpp"
#include "sensor_msgs/msg/nav_sat_status.hpp"

namespace
{
constexpr double kDegToRad = 0.017453292519943295;
constexpr double kGravity = 9.80665;

geometry_msgs::msg::Quaternion quaternion_from_rpy(double roll, double pitch, double yaw)
{
  const double cr = std::cos(roll * 0.5), sr = std::sin(roll * 0.5);
  const double cp = std::cos(pitch * 0.5), sp = std::sin(pitch * 0.5);
  const double cy = std::cos(yaw * 0.5), sy = std::sin(yaw * 0.5);
  geometry_msgs::msg::Quaternion value;
  value.w = cr * cp * cy + sr * sp * sy;
  value.x = sr * cp * cy - cr * sp * sy;
  value.y = cr * sp * cy + sr * cp * sy;
  value.z = cr * cp * sy - sr * sp * cy;
  return value;
}
}  // namespace

class Nav680Adapter final : public rclcpp::Node
{
public:
  Nav680Adapter() : Node("nav680_standard_adapter")
  {
    const auto source = declare_parameter<std::string>("source_topic", "/nav680_data");
    const auto imu_topic = declare_parameter<std::string>("imu_topic", "/sensing/imu/imu_data");
    const auto fix_topic = declare_parameter<std::string>("fix_topic", "/rtk_nav_fix_data");
    imu_pub_ = create_publisher<sensor_msgs::msg::Imu>(imu_topic, rclcpp::SensorDataQoS());
    fix_pub_ = create_publisher<sensor_msgs::msg::NavSatFix>(fix_topic, rclcpp::SensorDataQoS());
    subscription_ = create_subscription<nav680_ros2::msg::Nav>(
      source, rclcpp::SensorDataQoS(),
      [this](const nav680_ros2::msg::Nav::SharedPtr msg) { publish_standard(*msg); });
    RCLCPP_INFO(get_logger(), "NAV680 adapter: %s -> %s and %s", source.c_str(),
      imu_topic.c_str(), fix_topic.c_str());
  }

private:
  void publish_standard(const nav680_ros2::msg::Nav & nav)
  {
    sensor_msgs::msg::Imu imu;
    imu.header = nav.header;
    imu.orientation = quaternion_from_rpy(
      nav.roll * kDegToRad, nav.pitch * kDegToRad, nav.yaw * kDegToRad);
    imu.angular_velocity.x = nav.imu[3] * kDegToRad;
    imu.angular_velocity.y = nav.imu[4] * kDegToRad;
    imu.angular_velocity.z = nav.imu[5] * kDegToRad;
    imu.linear_acceleration.x = nav.imu[0] * kGravity;
    imu.linear_acceleration.y = nav.imu[1] * kGravity;
    imu.linear_acceleration.z = nav.imu[2] * kGravity;
    // The vendor packet does not publish covariance estimates.
    imu.orientation_covariance[0] = -1.0;
    imu.angular_velocity_covariance[0] = -1.0;
    imu.linear_acceleration_covariance[0] = -1.0;
    imu_pub_->publish(imu);

    sensor_msgs::msg::NavSatFix fix;
    fix.header = nav.header;
    fix.latitude = static_cast<double>(nav.lat) / 10000000.0;
    fix.longitude = static_cast<double>(nav.lon) / 10000000.0;
    fix.altitude = static_cast<double>(nav.hgt) / 1000.0;
    fix.status.service = sensor_msgs::msg::NavSatStatus::SERVICE_GPS;
    if (nav.fix_type == 0) {
      fix.status.status = sensor_msgs::msg::NavSatStatus::STATUS_NO_FIX;
    } else if (nav.fix_type >= 4) {
      fix.status.status = sensor_msgs::msg::NavSatStatus::STATUS_GBAS_FIX;
    } else {
      fix.status.status = sensor_msgs::msg::NavSatStatus::STATUS_FIX;
    }
    fix.position_covariance_type = sensor_msgs::msg::NavSatFix::COVARIANCE_TYPE_UNKNOWN;
    fix_pub_->publish(fix);
  }

  rclcpp::Subscription<nav680_ros2::msg::Nav>::SharedPtr subscription_;
  rclcpp::Publisher<sensor_msgs::msg::Imu>::SharedPtr imu_pub_;
  rclcpp::Publisher<sensor_msgs::msg::NavSatFix>::SharedPtr fix_pub_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<Nav680Adapter>());
  rclcpp::shutdown();
  return 0;
}
