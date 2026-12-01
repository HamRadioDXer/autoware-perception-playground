#pragma once
#include <rclcpp/serialization.hpp>
#include <rosbag2_cpp/writer.hpp>
#include <sensor_msgs/msg/image.hpp>
#include <sensor_msgs/msg/compressed_image.hpp>
#include <opencv2/imgcodecs.hpp>
#include <QFile>

namespace kalibr_test {
class SplitWriter : public rosbag2_cpp::writers::SequentialWriter {
public:
  void splitForTest() { split_bagfile(); }
};
inline void writeFile(const QString &path, const QByteArray &data) {
  QFile f(path);
  if (!f.open(QIODevice::WriteOnly) || f.write(data)!=data.size()) throw std::runtime_error("test file write failed");
}
template<class T>
std::shared_ptr<rosbag2_storage::SerializedBagMessage> serialize(const T &message, int i, bool sameTimestamp) {
  rclcpp::SerializedMessage serialized;
  rclcpp::Serialization<T>().serialize_message(&message,&serialized);
  const auto &r = serialized.get_rcl_serialized_message();
  auto out = std::make_shared<rosbag2_storage::SerializedBagMessage>();
  out->topic_name="/camera/image";
  out->time_stamp = 1000000000ULL + (sameTimestamp ? 0 : i*100000000ULL);
  out->serialized_data = std::shared_ptr<rcutils_uint8_array_t>(new rcutils_uint8_array_t(rcutils_get_zero_initialized_uint8_array()), [](rcutils_uint8_array_t *p){
    const auto rc = rcutils_uint8_array_fini(p); (void)rc; delete p;
  });
  auto a=rcutils_get_default_allocator();
  if (rcutils_uint8_array_init(out->serialized_data.get(),r.buffer_length,&a)!=RCUTILS_RET_OK) throw std::runtime_error("allocation failed");
  std::memcpy(out->serialized_data->buffer,r.buffer,r.buffer_length);
  out->serialized_data->buffer_length=r.buffer_length;
  return out;
}
inline void makeBag(const QString &path, int count=12, bool compressed=false, bool split=false, bool sameTimestamp=false) {
  auto implementation=std::make_unique<SplitWriter>();
  auto *splitter=implementation.get();
  rosbag2_cpp::Writer writer(std::move(implementation));
  rosbag2_storage::StorageOptions options; options.uri=path.toStdString(); options.storage_id="sqlite3";
  rosbag2_cpp::ConverterOptions converter; converter.input_serialization_format="cdr"; converter.output_serialization_format="cdr";
  writer.open(options,converter);
  rosbag2_storage::TopicMetadata topic; topic.name="/camera/image";
  topic.type=compressed ? "sensor_msgs/msg/CompressedImage" : "sensor_msgs/msg/Image"; topic.serialization_format="cdr";
  writer.create_topic(topic);
  for (int i=0;i<count;++i) {
    if (split && i==count/2) splitter->splitForTest();
    if (compressed) {
      sensor_msgs::msg::CompressedImage msg; msg.format="png"; msg.header.stamp.sec=1; msg.header.stamp.nanosec=i*1000000;
      cv::imencode(".png",cv::Mat(120,160,CV_8UC1,cv::Scalar(i)),msg.data);
      writer.write(serialize(msg,i,sameTimestamp));
    } else {
      sensor_msgs::msg::Image msg; msg.height=120; msg.width=160; msg.encoding="mono8"; msg.step=160;
      msg.header.stamp.sec=1; msg.header.stamp.nanosec=i*1000000; msg.data.assign(120*160,static_cast<uint8_t>(i));
      writer.write(serialize(msg,i,sameTimestamp));
    }
  }
  writer.close();
}
}
