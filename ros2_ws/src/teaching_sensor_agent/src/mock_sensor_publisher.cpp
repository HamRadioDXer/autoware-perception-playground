#include <algorithm>
#include <chrono>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/image.hpp"
#include "sensor_msgs/msg/imu.hpp"
#include "sensor_msgs/msg/nav_sat_fix.hpp"
#include "sensor_msgs/msg/point_cloud2.hpp"
#include "sensor_msgs/msg/point_field.hpp"

using namespace std::chrono_literals;

class MockSensorPublisher : public rclcpp::Node
{
public:
  MockSensorPublisher() : Node("teaching_sensor_mock_publisher")
  {
    const auto camera_topics = declare_parameter<std::vector<std::string>>(
      "camera_topics", {"/camera0/image_raw", "/camera1/image_raw", "/camera2/image_raw",
        "/camera3/image_raw", "/camera4/image_raw", "/camera5/image_raw"});
    lidar_topic_ = declare_parameter(
      "lidar_topic", "/sensing/lidar/top/concatenated/pointcloud");
    imu_topic_ = declare_parameter("imu_topic", "/sensing/imu/imu_data");
    gnss_topic_ = declare_parameter("gnss_topic", "/rtk_nav_fix_data");
    camera_hz_ = std::max(1.0, declare_parameter("camera_hz", 30.0));
    lidar_hz_ = std::max(1.0, declare_parameter("lidar_hz", 10.0));
    imu_hz_ = std::max(1.0, declare_parameter("imu_hz", 100.0));
    gnss_hz_ = std::max(1.0, declare_parameter("gnss_hz", 10.0));
    for (const auto & topic : camera_topics) {
      camera_publishers_.push_back(create_publisher<sensor_msgs::msg::Image>(
          topic, rclcpp::SensorDataQoS()));
    }
    lidar_publisher_ = create_publisher<sensor_msgs::msg::PointCloud2>(
      lidar_topic_, rclcpp::SensorDataQoS());
    imu_publisher_ = create_publisher<sensor_msgs::msg::Imu>(imu_topic_, rclcpp::SensorDataQoS());
    gnss_publisher_ = create_publisher<sensor_msgs::msg::NavSatFix>(
      gnss_topic_, rclcpp::SensorDataQoS());
    camera_timer_ = make_timer(camera_hz_, [this]() {publish_cameras();});
    lidar_timer_ = make_timer(lidar_hz_, [this]() {publish_lidar();});
    imu_timer_ = make_timer(imu_hz_, [this]() {publish_imu();});
    gnss_timer_ = make_timer(gnss_hz_, [this]() {publish_gnss();});
  }

private:
  template<typename CallbackT>
  rclcpp::TimerBase::SharedPtr make_timer(double hz, CallbackT callback)
  {
    return create_wall_timer(
      std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::duration<double>(1.0 / hz)),
      callback);
  }

  void publish_cameras()
  {
    for (std::size_t i = 0; i < camera_publishers_.size(); ++i) {
      sensor_msgs::msg::Image image;
      image.header.stamp = now();
      image.header.frame_id = "mock_camera_" + std::to_string(i);
      image.height = 48U;
      image.width = 64U;
      image.encoding = "mono8";
      image.is_bigendian = false;
      image.step = image.width;
      image.data.assign(
        static_cast<std::size_t>(image.step) * image.height,
        static_cast<uint8_t>(32U + (frame_counter_ + i * 17U) % 192U));
      camera_publishers_[i]->publish(image);
    }
    ++frame_counter_;
  }

  void publish_lidar()
  {
    sensor_msgs::msg::PointCloud2 cloud;
    cloud.header.stamp = now();
    cloud.header.frame_id = "mock_lidar";
    cloud.height = 1U;
    cloud.width = 16U;
    cloud.is_bigendian = false;
    cloud.is_dense = true;
    cloud.point_step = 16U;
    cloud.row_step = cloud.point_step * cloud.width;
    for (std::size_t i = 0; i < 4U; ++i) {
      sensor_msgs::msg::PointField field;
      field.name = i == 0U ? "x" : (i == 1U ? "y" : (i == 2U ? "z" : "intensity"));
      field.offset = static_cast<uint32_t>(i * 4U);
      field.datatype = sensor_msgs::msg::PointField::FLOAT32;
      field.count = 1U;
      cloud.fields.push_back(field);
    }
    cloud.data.resize(cloud.row_step, 0U);
    lidar_publisher_->publish(cloud);
  }

  void publish_imu()
  {
    sensor_msgs::msg::Imu imu;
    imu.header.stamp = now();
    imu.header.frame_id = "mock_imu";
    imu.orientation.w = 1.0;
    imu.linear_acceleration.z = 9.80665;
    imu_publisher_->publish(imu);
  }

  void publish_gnss()
  {
    sensor_msgs::msg::NavSatFix fix;
    fix.header.stamp = now();
    fix.header.frame_id = "mock_gnss";
    fix.status.status = sensor_msgs::msg::NavSatStatus::STATUS_FIX;
    fix.latitude = 31.2304;
    fix.longitude = 121.4737;
    fix.altitude = 4.0;
    gnss_publisher_->publish(fix);
  }

  std::string lidar_topic_;
  std::string imu_topic_;
  std::string gnss_topic_;
  double camera_hz_{30.0};
  double lidar_hz_{10.0};
  double imu_hz_{100.0};
  double gnss_hz_{10.0};
  uint64_t frame_counter_{0U};
  std::vector<rclcpp::Publisher<sensor_msgs::msg::Image>::SharedPtr> camera_publishers_;
  rclcpp::Publisher<sensor_msgs::msg::PointCloud2>::SharedPtr lidar_publisher_;
  rclcpp::Publisher<sensor_msgs::msg::Imu>::SharedPtr imu_publisher_;
  rclcpp::Publisher<sensor_msgs::msg::NavSatFix>::SharedPtr gnss_publisher_;
  rclcpp::TimerBase::SharedPtr camera_timer_;
  rclcpp::TimerBase::SharedPtr lidar_timer_;
  rclcpp::TimerBase::SharedPtr imu_timer_;
  rclcpp::TimerBase::SharedPtr gnss_timer_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<MockSensorPublisher>());
  rclcpp::shutdown();
  return 0;
}
