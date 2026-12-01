#include "ufldv2/detector.hpp"

#include <cv_bridge/cv_bridge.h>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/image_encodings.hpp>
#include <sensor_msgs/msg/image.hpp>
#include <ufldv2_ros2/msg/lane.hpp>
#include <ufldv2_ros2/msg/lane_array.hpp>
#include <ufldv2_ros2/msg/lane_point.hpp>

#include <chrono>
#include <functional>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>

namespace ufldv2_ros2_node {

class LaneDetectorNode final : public rclcpp::Node {
 public:
  explicit LaneDetectorNode(const rclcpp::NodeOptions& options)
      : Node("ufldv2_lane_detector", options) {
    const auto engine_path = declare_parameter<std::string>("engine_path", "");
    const auto input_topic =
        declare_parameter<std::string>("input_topic", "/camera/image_raw");
    const auto overlay_topic = declare_parameter<std::string>(
        "overlay_topic", "/perception/ufldv2/overlay");
    const auto lanes_topic = declare_parameter<std::string>(
        "lanes_topic", "/perception/ufldv2/lanes");
    const auto publish_overlay =
        declare_parameter<bool>("publish_overlay", true);

    if (engine_path.empty()) {
      throw std::invalid_argument(
          "Parameter 'engine_path' is required and must name a TensorRT engine");
    }
    detector_ = std::make_unique<ufldv2::Detector>(engine_path);

    lanes_publisher_ = create_publisher<ufldv2_ros2::msg::LaneArray>(
        lanes_topic, rclcpp::SensorDataQoS().keep_last(1));
    if (publish_overlay) {
      overlay_publisher_ = create_publisher<sensor_msgs::msg::Image>(
          overlay_topic, rclcpp::SensorDataQoS().keep_last(1));
    }
    image_subscription_ = create_subscription<sensor_msgs::msg::Image>(
        input_topic, rclcpp::SensorDataQoS().keep_last(1),
        std::bind(&LaneDetectorNode::OnImage, this, std::placeholders::_1));

    RCLCPP_INFO(get_logger(),
                "UFLDv2 ready: input=%s, lanes=%s, overlay=%s, engine=%s",
                input_topic.c_str(), lanes_topic.c_str(),
                publish_overlay ? overlay_topic.c_str() : "disabled",
                engine_path.c_str());
  }

 private:
  void OnImage(const sensor_msgs::msg::Image::ConstSharedPtr& message) {
    try {
      const auto image = cv_bridge::toCvShare(
          message, sensor_msgs::image_encodings::BGR8);
      const auto detection = detector_->Infer(image->image);

      ufldv2_ros2::msg::LaneArray lane_array;
      lane_array.header = message->header;
      lane_array.inference_ms = static_cast<float>(detection.inference_ms);
      lane_array.preprocess_ms = static_cast<float>(detection.preprocess_ms);
      lane_array.transfer_ms = static_cast<float>(detection.transfer_ms);
      lane_array.postprocess_ms = static_cast<float>(detection.postprocess_ms);
      lane_array.end_to_end_ms = static_cast<float>(detection.end_to_end_ms);
      lane_array.lanes.reserve(detection.lanes.size());
      for (const auto& detected_lane : detection.lanes) {
        ufldv2_ros2::msg::Lane lane;
        lane.id = detected_lane.id;
        lane.points.reserve(detected_lane.points.size());
        for (const auto& detected_point : detected_lane.points) {
          ufldv2_ros2::msg::LanePoint point;
          point.x = detected_point.x;
          point.y = detected_point.y;
          lane.points.push_back(point);
        }
        lane_array.lanes.push_back(std::move(lane));
      }
      lanes_publisher_->publish(std::move(lane_array));

      if (overlay_publisher_ && overlay_publisher_->get_subscription_count() > 0) {
        const auto rendered = detector_->Render(image->image, detection);
        auto overlay = cv_bridge::CvImage(
            message->header, sensor_msgs::image_encodings::BGR8, rendered)
                           .toImageMsg();
        overlay_publisher_->publish(std::move(*overlay));
      }
    } catch (const std::exception& error) {
      RCLCPP_ERROR_THROTTLE(get_logger(), *get_clock(), 2000,
                            "UFLDv2 frame failed: %s", error.what());
    }
  }

  std::unique_ptr<ufldv2::Detector> detector_;
  rclcpp::Subscription<sensor_msgs::msg::Image>::SharedPtr image_subscription_;
  rclcpp::Publisher<sensor_msgs::msg::Image>::SharedPtr overlay_publisher_;
  rclcpp::Publisher<ufldv2_ros2::msg::LaneArray>::SharedPtr lanes_publisher_;
};

}  // namespace ufldv2_ros2_node

int main(int argc, char** argv) {
  rclcpp::init(argc, argv);
  try {
    rclcpp::executors::SingleThreadedExecutor executor;
    auto node = std::make_shared<ufldv2_ros2_node::LaneDetectorNode>(
        rclcpp::NodeOptions().use_intra_process_comms(true));
    executor.add_node(node);
    executor.spin();
  } catch (const std::exception& error) {
    std::cerr << "Failed to start UFLDv2 ROS 2 node: " << error.what() << '\n';
    rclcpp::shutdown();
    return 1;
  }
  rclcpp::shutdown();
  return 0;
}
