/* 
Developer: Chunran Zheng <zhengcr@connect.hku.hk>

This file is subject to the terms and conditions outlined in the 'LICENSE' file,
which is included as part of this source code package.
*/

#ifndef DATA_PREPROCESS_HPP
#define DATA_PREPROCESS_HPP

#include "CustomMsg.h"
#include <Eigen/Core>
#include <pcl/io/pcd_io.h>
#include <pcl/point_cloud.h>
#include <pcl/point_types.h>
#include <pcl_conversions/pcl_conversions.h>
#include <rclcpp/rclcpp.hpp>
#include <rclcpp/serialization.hpp>
#include <rosbag2_cpp/readers/sequential_reader.hpp>
#include <rosbag2_storage/storage_options.hpp>
#include <sensor_msgs/msg/point_cloud2.hpp>
#include <sensor_msgs/point_cloud2_iterator.hpp>
#include <fstream>
#include "common_lib.h"

using namespace std;

enum class LiDARType : int {
    Unknown = 0,
    Solid   = 1,   // 固态（如 Livox）
    Mech    = 2    // 机械式多线
};

class DataPreprocess
{
public:
    pcl::PointCloud<Common::Point>::Ptr cloud_input_;
    cv::Mat img_input_;
    LiDARType lidar_type_{LiDARType::Unknown};
    LiDARType lidarType() const { return lidar_type_; }

    DataPreprocess(Params &params)
        : cloud_input_(new pcl::PointCloud<Common::Point>)
    {
        const auto logger = rclcpp::get_logger("DataPreprocess");
        string bag_path   = params.bag_path;
        string image_path = params.image_path;
        string lidar_topic = params.lidar_topic;

        // 读图像
        img_input_ = cv::imread(image_path, cv::IMREAD_UNCHANGED);
        if (img_input_.empty())
        {
            RCLCPP_ERROR_STREAM(logger, "Loading the image " << image_path << " failed");
            return;
        }

        // 先检查包是否存在
        std::fstream file_;
        file_.open(bag_path, ios::in);
        if (!file_)
        {
            RCLCPP_ERROR_STREAM(logger, "Loading the rosbag " << bag_path << " failed");
            return;
        }
        file_.close();
        RCLCPP_INFO(logger, "Loading the rosbag %s", bag_path.c_str());

        // ---- rosbag2 read ----
        rosbag2_cpp::readers::SequentialReader reader;
        rosbag2_storage::StorageOptions storage_options;
        storage_options.uri = bag_path;
        // Accept both sqlite3 (.db3) and mcap (.mcap) bags
        storage_options.storage_id = "";  // auto-detect
        try {
            reader.open(storage_options, {});
        } catch (const std::exception &e) {
            RCLCPP_ERROR_STREAM(logger, "LOADING BAG FAILED: " << e.what());
            return;
        }

        // 获取 lidar topic 的消息类型
        std::string lidar_msg_type;
        for (const auto &tnt : reader.get_all_topics_and_types())
        {
            if (tnt.name == lidar_topic)
            {
                lidar_msg_type = tnt.type;
                break;
            }
        }
        if (lidar_msg_type.empty())
        {
            RCLCPP_ERROR(logger, "Topic '%s' not found in bag.", lidar_topic.c_str());
            return;
        }

        const bool is_livox = (lidar_msg_type.find("CustomMsg") != std::string::npos);

        while (reader.has_next())
        {
            auto bag_msg = reader.read_next();
            if (bag_msg->topic_name != lidar_topic) continue;

            rclcpp::SerializedMessage serialized(*bag_msg->serialized_data);

            // 1) Livox 自定义消息（含 line 字段）
            if (is_livox)
            {
                livox_ros_driver2::msg::CustomMsg livox_msg;
                rclcpp::Serialization<livox_ros_driver2::msg::CustomMsg> s;
                s.deserialize_message(&serialized, &livox_msg);

                lidar_type_ = LiDARType::Solid;
                cloud_input_->reserve(cloud_input_->size() + livox_msg.point_num);
                for (uint32_t i = 0; i < livox_msg.point_num; ++i)
                {
                    Common::Point p;
                    p.x = livox_msg.points[i].x;
                    p.y = livox_msg.points[i].y;
                    p.z = livox_msg.points[i].z;
                    p.intensity = static_cast<float>(livox_msg.points[i].reflectivity);
                    p.ring = static_cast<std::uint16_t>(livox_msg.points[i].line);
                    cloud_input_->push_back(p);
                }
                continue;
            }

            // 2) 机械雷达 / 通用 PointCloud2
            {
                sensor_msgs::msg::PointCloud2 pcl_msg;
                rclcpp::Serialization<sensor_msgs::msg::PointCloud2> s;
                s.deserialize_message(&serialized, &pcl_msg);

                bool has_ring = false;
                bool has_intensity = false;
                bool has_reflectivity = false;
                for (const auto &f : pcl_msg.fields)
                {
                    if (f.name == "ring") has_ring = true;
                    if (f.name == "intensity") has_intensity = true;
                    if (f.name == "reflectivity") has_reflectivity = true;
                }

                if (has_ring)
                    lidar_type_ = LiDARType::Mech;
                else
                    lidar_type_ = LiDARType::Solid;

                sensor_msgs::PointCloud2ConstIterator<float> it_x(pcl_msg, "x");
                sensor_msgs::PointCloud2ConstIterator<float> it_y(pcl_msg, "y");
                sensor_msgs::PointCloud2ConstIterator<float> it_z(pcl_msg, "z");

                std::unique_ptr<sensor_msgs::PointCloud2ConstIterator<std::uint16_t>> it_ring_ptr;
                std::unique_ptr<sensor_msgs::PointCloud2ConstIterator<float>> it_intensity_ptr;
                if (has_ring)
                    it_ring_ptr.reset(new sensor_msgs::PointCloud2ConstIterator<std::uint16_t>(pcl_msg, "ring"));
                if (has_intensity)
                    it_intensity_ptr.reset(new sensor_msgs::PointCloud2ConstIterator<float>(pcl_msg, "intensity"));
                else if (has_reflectivity)
                    it_intensity_ptr.reset(new sensor_msgs::PointCloud2ConstIterator<float>(pcl_msg, "reflectivity"));

                const size_t n = static_cast<size_t>(pcl_msg.width) * pcl_msg.height;
                cloud_input_->reserve(cloud_input_->size() + n);

                for (size_t i = 0; i < n; ++i, ++it_x, ++it_y, ++it_z)
                {
                    Common::Point p;
                    p.x = *it_x;
                    p.y = *it_y;
                    p.z = *it_z;

                    if (it_ring_ptr)
                    {
                        p.ring = **it_ring_ptr;
                        ++(*it_ring_ptr);
                    }
                    else
                    {
                        p.ring = 0xFFFF;
                    }
                    if (it_intensity_ptr)
                    {
                        p.intensity = **it_intensity_ptr;
                        ++(*it_intensity_ptr);
                    }
                    else
                    {
                        p.intensity = 0.0f;
                    }

                    cloud_input_->push_back(p);
                }
            }
        }

        RCLCPP_INFO(logger, "Loaded %zu points from the rosbag.", cloud_input_->size());
    }
};

typedef std::shared_ptr<DataPreprocess> DataPreprocessPtr;

#endif // DATA_PREPROCESS_HPP
