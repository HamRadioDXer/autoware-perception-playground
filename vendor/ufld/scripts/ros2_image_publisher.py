#!/usr/bin/env python3
"""Small ROS 2 image publisher for validating the local UFLDv2 node."""

import cv2
import rclpy
from cv_bridge import CvBridge
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image


class ImagePublisher(Node):
    def __init__(self) -> None:
        super().__init__("ufldv2_test_image_publisher")
        image_path = self.declare_parameter("image_path", "").value
        topic = self.declare_parameter("topic", "/camera/image_raw").value
        rate_hz = float(self.declare_parameter("rate_hz", 2.0).value)
        frame_id = self.declare_parameter("frame_id", "camera").value
        frame_index = int(self.declare_parameter("frame_index", 0).value)
        if not image_path:
            raise ValueError("Parameter 'image_path' is required")
        self.image = cv2.imread(image_path, cv2.IMREAD_COLOR)
        if self.image is None:
            capture = cv2.VideoCapture(image_path)
            capture.set(cv2.CAP_PROP_POS_FRAMES, max(frame_index, 0))
            success, self.image = capture.read()
            capture.release()
            if not success:
                raise ValueError(f"Could not read image or video: {image_path}")
        self.frame_id = frame_id
        self.bridge = CvBridge()
        self.publisher = self.create_publisher(Image, topic, qos_profile_sensor_data)
        self.timer = self.create_timer(1.0 / max(rate_hz, 0.1), self.publish_image)
        self.get_logger().info(f"Publishing {image_path} on {topic}")

    def publish_image(self) -> None:
        message = self.bridge.cv2_to_imgmsg(self.image, encoding="bgr8")
        message.header.stamp = self.get_clock().now().to_msg()
        message.header.frame_id = self.frame_id
        self.publisher.publish(message)


def main() -> None:
    rclpy.init()
    node = ImagePublisher()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
