// Selected-topic local MCAP recording. No image payload goes through the Web API.
#include <rclcpp/rclcpp.hpp>
#include <rclcpp/generic_subscription.hpp>
#include <rosbag2_cpp/writer.hpp>
#include <rosbag2_cpp/reader.hpp>
#include <sensor_msgs/msg/compressed_image.hpp>
#include <sensor_msgs/msg/image.hpp>
#include <sensor_msgs/msg/point_cloud2.hpp>
#include <sensor_msgs/msg/imu.hpp>
#include <sensor_msgs/msg/nav_sat_fix.hpp>
#include <std_msgs/msg/string.hpp>
#include <can_msgs/msg/frame.hpp>
#include <tf2_msgs/msg/tf_message.hpp>
#include <teaching_interfaces/srv/capture_command.hpp>
#include <opencv2/imgcodecs.hpp>
#include <nlohmann/json.hpp>
#include <filesystem>
#include <fstream>
#include <chrono>
#include <mutex>
#include <thread>
#include <condition_variable>
#include <deque>
#include <set>
#include <map>
#include <regex>
#include <cmath>
#include <algorithm>
#include <sys/file.h>
#include <fcntl.h>
#include <unistd.h>
#include "teaching_bag_manager/job_contract.hpp"

using J=nlohmann::json;
namespace fs=std::filesystem;
using Clock=std::chrono::steady_clock;
using Command=teaching_interfaces::srv::CaptureCommand;
static int64_t mono(){return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now().time_since_epoch()).count();}
static int64_t wall(){return std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::system_clock::now().time_since_epoch()).count();}
static J read_json(const fs::path& p){std::ifstream f(p);J v;f>>v;return v;}
static void save(const fs::path& p,const J& v){std::string error;if(!teaching_bag_manager::atomic_write_json(p,v.dump(),error))throw std::runtime_error(error);}
template<class T> static T decode(const rclcpp::SerializedMessage& s){T m;rclcpp::Serialization<T>().deserialize_message(&s,&m);return m;}
static int64_t stamp(const builtin_interfaces::msg::Time& t){return int64_t(t.sec)*1000000000LL+t.nanosec;}
struct Item {std::shared_ptr<rclcpp::SerializedMessage> data;std::string topic,type;int64_t time;};

class SelectedCapture:public rclcpp::Node {
  fs::path jobs_,root_,output_;
  J request_,result_,sources_=J::array();
  std::string job_,state_="IDLE",error_;
  std::mutex mutex_;
  std::condition_variable cv_;
  std::deque<Item> queue_;
  size_t queued_bytes_=0,limit_=1024UL*1024*1024,queue_peak_=0;
  double write_max_ms_=0;
  bool finish_=false,finished_=false,cancel_=false;
  bool interrupted_=false;
  int lock_fd_=-1;
  uint64_t reserve_=5ULL*1024*1024*1024;
  std::thread writer_thread_;
  // fsync can wait behind large MCAP writes. Never perform it on a ROS
  // subscription/control executor or while holding the recording mutex.
  std::thread status_thread_;
  std::mutex status_mutex_;
  std::condition_variable status_cv_;
  std::map<fs::path,J> status_pending_;
  bool status_stopping_=false;
  int status_write_delay_ms_=0;
  std::vector<std::shared_ptr<rclcpp::GenericSubscription>> subs_;
  std::vector<rclcpp::Subscription<std_msgs::msg::String>::SharedPtr> meta_subs_;
  std::map<std::string,int64_t> last_rx_;
  std::map<std::string,int64_t> last_image_stamp_,last_publication_stamp_;
  std::map<std::string,Item> latched_;
  std::map<std::string,uint64_t> counts_;
  std::map<std::string,uint64_t> received_,topic_bytes_;
  std::map<std::string,std::map<int64_t,J>> metadata_;
  std::map<std::string,int> pipeline_errors_;
  int64_t preparing_=0,ready_since_=0,start_=0,end_=0,start_ros_=0,end_ros_=0,stopped_=0;
  uint64_t warm_bytes_=0,written_bytes_=0;
  double duration_=0;
  rclcpp::Service<Command>::SharedPtr service_;
  rclcpp::TimerBase::SharedPtr timer_;
  rclcpp::TimerBase::SharedPtr discovery_timer_;
  std::map<std::string,std::string> allow_;
  std::map<std::string,std::string> offered_qos_;
  fs::path result_path() const{return jobs_/"results-v2"/(job_+".result.json");}
  bool active() const{return state_=="PREPARING"||state_=="RUNNING"||state_=="DRAINING"||state_=="VALIDATING";}
  void queue_status(const fs::path& path,J value){
    std::lock_guard<std::mutex> lock(status_mutex_);
    if(!status_pending_.count(path)&&status_pending_.size()>=16)throw std::runtime_error("status persistence queue full");
    status_pending_[path]=std::move(value);status_cv_.notify_one();
  }
  void status_loop(){
    while(true){fs::path path;J value;
      {std::unique_lock<std::mutex> lock(status_mutex_);
        status_cv_.wait(lock,[this]{return status_stopping_||!status_pending_.empty();});
        if(status_pending_.empty())return;
        auto first=status_pending_.begin();path=first->first;value=std::move(first->second);status_pending_.erase(first);
      }
      try{
        if(status_write_delay_ms_)std::this_thread::sleep_for(std::chrono::milliseconds(status_write_delay_ms_));
        save(path,value);
      }catch(const std::exception& e){
        std::lock_guard<std::mutex> lock(mutex_);error_=std::string("状态持久化失败：")+e.what();
        RCLCPP_ERROR(get_logger(),"status persistence: %s",e.what());
      }
    }
  }
  void persist(){
    double elapsed=start_?std::min(duration_,double((stopped_?stopped_:mono())-start_)/1e9):0;
    result_["schema_version"]=2;result_["job_id"]=job_;result_["status"]=state_;result_["error"]=error_;
    result_["elapsed_sec"]=elapsed;result_["progress_percent"]=duration_?100*elapsed/duration_:0;
    result_["size_bytes"]=written_bytes_;
    result_["queue_peak_bytes"]=queue_peak_;result_["maximum_writer_call_ms"]=write_max_ms_;
    J topics=J::object();if(request_.value("validate_after_recording",true)||!active())for(auto& s:sources_){auto topic=s["topic"].get<std::string>();topics[topic]={{"messages",counts_[topic]},{"received",received_[topic]},{"size_bytes",topic_bytes_[topic]},{"fps",elapsed>0?counts_[topic]/elapsed:0}};
      topics[topic]["waiting_for_data"]=state_=="RUNNING"&&s.at("group")!="transform"&&last_rx_.count(topic)&&mono()-last_rx_[topic]>1000000000LL;
    }
    result_["topics"]=topics;queue_status(result_path(),result_);
  }
  void recover(){
    for(auto& e:fs::directory_iterator(jobs_/"requests-v2")){
      if(e.path().extension()!=".json")continue;
      try{auto req=read_json(e.path());auto id=req.at("job_id").get<std::string>();
        auto out=jobs_/"results-v2"/(id+".result.json");
        if(fs::exists(out)){
          auto r=read_json(out);std::string status=r.value("status","");
          if(status=="PENDING"||status=="PREPARING"||status=="RUNNING"||status=="DRAINING"||status=="VALIDATING"){
            r["status"]="INTERRUPTED";r["error"]="录包服务重启，原任务已中断，请重新采集";save(out,r);
          }
        }
      }catch(const std::exception& e){RCLCPP_ERROR(get_logger(),"recovery: %s",e.what());}
    }
  }
  void begin(const std::string& id){
    if(!std::regex_match(id,std::regex("[a-f0-9]{32}")))throw std::runtime_error("invalid job id");
    if(active()) {if(id==job_)return;throw std::runtime_error("DEVICE_BUSY");}
    auto existing=jobs_/"results-v2"/(id+".result.json");
    if(fs::exists(existing))return;
    auto req=read_json(jobs_/"requests-v2"/(id+".request.json"));
    if(req.at("job_id")!=id||req.value("schema_version",0)!=2||req.value("storage_id","")!="mcap")throw std::runtime_error("invalid capture contract");
    auto duration=req.at("duration_sec").get<double>();
    if(duration!=10&&duration!=15&&duration!=20&&duration!=30)throw std::runtime_error("duration not allowed");
    auto sources=req.at("sources");if(!sources.is_array()||sources.empty()||sources.size()>20)throw std::runtime_error("invalid selection");
    std::set<std::string> unique;bool sensor=false;
    for(auto& s:sources){auto t=s.at("topic").get<std::string>();
      if(!unique.insert(t).second||!allow_.count(t)||allow_.at(t)!=s.at("msg_type"))throw std::runtime_error("topic not in allowlist");
      sensor|=s.at("group")!="transform";
      if(s.contains("metadata_topic")){
        const auto channel=s.at("id").get<std::string>();
        if(!std::regex_match(channel,std::regex("video[0-5]"))||s["metadata_topic"]!="/teaching/camera_recording/"+channel+"/frames")throw std::runtime_error("invalid camera metadata channel");
      }
    }
    if(!sensor)throw std::runtime_error("at least one sensor required");
    fs::path output;std::string why;
    if(!teaching_bag_manager::is_strict_descendant(root_,req.at("output_path").get<std::string>(),output,why)||fs::exists(output))throw std::runtime_error("invalid or existing output");
    if(writer_thread_.joinable())writer_thread_.join();
    request_=req;sources_=sources;job_=id;output_=output;duration_=duration;
    queue_.clear();queued_bytes_=queue_peak_=0;write_max_ms_=0;counts_.clear();metadata_.clear();pipeline_errors_.clear();last_rx_.clear();latched_.clear();last_image_stamp_.clear();last_publication_stamp_.clear();
    received_.clear();topic_bytes_.clear();
    finish_=finished_=cancel_=false;error_.clear();result_=J::object();start_=end_=start_ros_=end_ros_=stopped_=0;written_bytes_=warm_bytes_=0;
    interrupted_=false;reserve_=std::max(5ULL*1024*1024*1024,req.value("disk_reserve_bytes",5ULL*1024*1024*1024));
    preparing_=mono();ready_since_=0;state_="PREPARING";
    limit_=req.value("queue_limit_bytes",1024UL*1024*1024);limit_=std::min(limit_,1024UL*1024*1024);
    subs_.clear();meta_subs_.clear();
    // Subscribe to metadata before JPEG to capture the source side of every recorded frame.
    for(auto& s:sources_) if(s.contains("metadata_topic")){
      auto topic=s.at("topic").get<std::string>();
      meta_subs_.push_back(create_subscription<std_msgs::msg::String>(s.at("metadata_topic").get<std::string>(),rclcpp::QoS(2048).reliable(),
        [this,topic](std_msgs::msg::String::ConstSharedPtr m){
          std::lock_guard<std::mutex> lock(mutex_);if(!active()||state_=="VALIDATING")return;
          try{auto v=J::parse(m->data);auto phase=v.at("phase").get<std::string>();
            if(phase=="queue_overrun"){
              if(state_=="PREPARING"){ready_since_=0;warm_bytes_=0;return;}
              const auto t=v.at("stamp_ns").get<int64_t>();
              if(t<start_ros_||t>=end_ros_)return;
              ++pipeline_errors_[topic];error_="相机录制队列溢出，已有数据已保留，请重新录制";return;
            }
            if(phase=="error"){++pipeline_errors_[topic];error_="相机录制分支异常："+v.value("message","");return;}
            if(!request_.value("validate_after_recording",true))return;
            auto t=v.at("stamp_ns").get<int64_t>();
            if(phase=="published")last_publication_stamp_[topic]=t;
            auto& entry=metadata_[topic][t];entry[phase]=v;
            if(metadata_[topic].size()>12000){error_="camera metadata exceeded bounded task size";}
          }catch(const std::exception&){error_="invalid camera recording metadata";}
        }));
    }
    for(auto& s:sources_){
      auto topic=s.at("topic").get<std::string>(),type=s.at("msg_type").get<std::string>();
      const bool camera=s.contains("metadata_topic"),latched=topic=="/tf_static",verify=req.value("validate_after_recording",true);
      rclcpp::QoS qos=latched?rclcpp::QoS(1).reliable().transient_local():camera?rclcpp::QoS(90).reliable():rclcpp::QoS(100).best_effort();
      const auto publishers=get_publishers_info_by_topic(topic);
      if(!camera&&!latched&&!publishers.empty()&&std::all_of(publishers.begin(),publishers.end(),[](const auto& p){return p.qos_profile().reliability()==rclcpp::ReliabilityPolicy::Reliable;}))qos.reliable();
      // JSON is valid YAML. rosbag2 uses these profiles on playback, including
      // transient-local /tf_static, instead of silently reverting durability.
      const auto q=qos.get_rmw_qos_profile();
      offered_qos_[topic]=J::array({{{"history",q.history},{"depth",q.depth},{"reliability",q.reliability},{"durability",q.durability},
        {"deadline",{{"sec",q.deadline.sec},{"nsec",q.deadline.nsec}}},{"lifespan",{{"sec",q.lifespan.sec},{"nsec",q.lifespan.nsec}}},
        {"liveliness",q.liveliness},{"liveliness_lease_duration",{{"sec",q.liveliness_lease_duration.sec},{"nsec",q.liveliness_lease_duration.nsec}}},
        {"avoid_ros_namespace_conventions",q.avoid_ros_namespace_conventions}}}).dump();
      subs_.push_back(create_generic_subscription(topic,type,qos,[this,topic,type,camera,latched,verify](std::shared_ptr<rclcpp::SerializedMessage> data){
        auto received=mono();int64_t time=wall();
        if(camera&&verify){try{time=stamp(decode<sensor_msgs::msg::CompressedImage>(*data).header.stamp);}catch(const std::exception&){std::lock_guard<std::mutex> lock(mutex_);error_="invalid camera message";return;}}
        std::lock_guard<std::mutex> lock(mutex_);if(!active())return;
        last_rx_[topic]=received;Item item{data,topic,type,time};if(latched)latched_[topic]=item;
        if(camera)last_image_stamp_[topic]=time;
        if(state_=="PREPARING"){warm_bytes_+=data->size();return;}
        if((state_!="RUNNING"&&state_!="DRAINING")||time<start_ros_||time>=end_ros_)return;
        if((!camera||!verify)&&received>=end_)return;
        ++received_[topic];
        if(queued_bytes_+data->size()>limit_){error_="写盘队列溢出，录制不完整";return;}
        queue_.push_back(std::move(item));queued_bytes_+=data->size();queue_peak_=std::max(queue_peak_,queued_bytes_);cv_.notify_one();
      }));
    }
    persist();
  }
  bool valid_payload(const std::string& type,const rclcpp::SerializedMessage& bytes,J& row,int64_t& t){
    if(type=="sensor_msgs/msg/CompressedImage"){
      auto m=decode<sensor_msgs::msg::CompressedImage>(bytes);t=stamp(m.header.stamp);
      if(m.format.find("jpeg")==std::string::npos||m.data.size()<4||m.data[0]!=0xff||m.data[1]!=0xd8||m.data[m.data.size()-2]!=0xff||m.data.back()!=0xd9)return false;
      auto im=cv::imdecode(m.data,cv::IMREAD_COLOR);if(im.empty())return false;
      if(row.contains("width")&&(row["width"]!=im.cols||row["height"]!=im.rows))return false;
      row["width"]=im.cols;row["height"]=im.rows;row["decoded_frames"]=row.value("decoded_frames",0)+1;
      return im.cols==1920&&im.rows==1080;
    }
    if(type=="sensor_msgs/msg/Image"){auto m=decode<sensor_msgs::msg::Image>(bytes);return m.width&&m.height&&m.step&&m.data.size()>=size_t(m.step)*m.height;}
    if(type=="sensor_msgs/msg/PointCloud2"){auto m=decode<sensor_msgs::msg::PointCloud2>(bytes);return m.width&&m.height&&m.point_step&&m.row_step&&m.data.size()>=size_t(m.row_step)*m.height;}
    if(type=="sensor_msgs/msg/Imu"){auto m=decode<sensor_msgs::msg::Imu>(bytes);return std::isfinite(m.angular_velocity.x)&&std::isfinite(m.angular_velocity.y)&&std::isfinite(m.angular_velocity.z)&&std::isfinite(m.linear_acceleration.x)&&std::isfinite(m.linear_acceleration.y)&&std::isfinite(m.linear_acceleration.z);}
    if(type=="sensor_msgs/msg/NavSatFix"){auto m=decode<sensor_msgs::msg::NavSatFix>(bytes);return std::isfinite(m.latitude)&&std::isfinite(m.longitude)&&std::abs(m.latitude)<=90&&std::abs(m.longitude)<=180;}
    if(type=="can_msgs/msg/Frame"){auto m=decode<can_msgs::msg::Frame>(bytes);return m.dlc<=8;}
    if(type=="tf2_msgs/msg/TFMessage")return !decode<tf2_msgs::msg::TFMessage>(bytes).transforms.empty();
    return false;
  }
  J validate(){
    J validation={{"readable",false},{"duration_sec",duration_},{"topics",J::object()},{"reasons",J::array()}};
    auto& rows=validation["topics"];std::map<std::string,int64_t> previous;
    std::map<std::string,std::set<int64_t>> bag_stamps;
    for(auto& s:sources_){auto t=s["topic"].get<std::string>();rows[t]={{"messages",0},{"msg_type",s["msg_type"]},{"sample_valid",true},{"timestamps_monotonic",true},{"max_gap_ms",0.0},{"pipeline_errors",pipeline_errors_[t]}};}
    rosbag2_cpp::Reader reader;rosbag2_storage::StorageOptions options;options.uri=output_.string();options.storage_id="mcap";
    reader.open(options,rosbag2_cpp::ConverterOptions{"cdr","cdr"});
    for(auto& topic:reader.get_all_topics_and_types())if(!rows.contains(topic.name)||rows[topic.name]["msg_type"]!=topic.type)throw std::runtime_error("Bag contains unselected or mismatched topics");
    while(reader.has_next()){
      auto msg=reader.read_next();auto& row=rows.at(msg->topic_name);row["messages"]=row["messages"].get<uint64_t>()+1;
      rclcpp::SerializedMessage serialized(*msg->serialized_data);int64_t time=msg->time_stamp;
      bool valid=false;try{valid=valid_payload(row["msg_type"],serialized,row,time);}catch(const std::exception&){}
      row["sample_valid"]=row["sample_valid"].get<bool>()&&valid;
      if(previous.count(msg->topic_name)){
        auto gap=time-previous[msg->topic_name];if(gap<=0)row["timestamps_monotonic"]=false;
        row["max_gap_ms"]=std::max(row["max_gap_ms"].get<double>(),gap/1e6);
      }else row["first_stamp_ns"]=time;
      previous[msg->topic_name]=time;row["last_stamp_ns"]=time;bag_stamps[msg->topic_name].insert(time);
    }
    reader.close();
    for(auto& s:sources_){auto topic=s["topic"].get<std::string>();auto& row=rows[topic];auto count=row["messages"].get<uint64_t>();row["fps"]=count/duration_;
      if(s.contains("metadata_topic")){
        uint64_t source=0,published=0,encoded=0;std::set<int64_t> source_stamps,published_stamps,encoded_stamps;
        for(auto& [t,v]:metadata_[topic])if(t>=start_ros_&&t<end_ros_){
          if(v.contains("source")){++source;source_stamps.insert(t);}if(v.contains("published")){++published;published_stamps.insert(t);}
          if(v.contains("encoded")){++encoded;encoded_stamps.insert(t);}
        }
        row["source_frames"]=source;row["published_frames"]=published;row["encoded_frames"]=encoded;
        if(source_stamps!=bag_stamps[topic]||published_stamps!=bag_stamps[topic]||encoded_stamps!=bag_stamps[topic])row["pipeline_errors"]=row["pipeline_errors"].get<int>()+1;
      }
      row["received_messages"]=received_[topic];row["size_bytes"]=topic_bytes_[topic];
      if(count!=counts_[topic])row["sample_valid"]=false;
    }
    validation["readable"]=true;return validation;
  }
  void release_bag_cache(bool durable){
    // Jetson NVMM needs allocatable pages, not merely Linux MemAvailable.
    // Completed multi-GB Bags otherwise retain most RAM as page cache and
    // cause direct reclaim/CMA stalls on later recordings. Touch only this
    // job's own files; never drop global caches or change VM settings.
    for(const auto& entry:fs::directory_iterator(output_)){
      if(entry.path().extension()!=".mcap"||!entry.is_regular_file())continue;
      int fd=::open(entry.path().c_str(),O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
      if(fd<0)throw std::runtime_error("Cannot open completed MCAP for durability check");
      if(durable&&::fsync(fd)!=0){::close(fd);throw std::runtime_error("MCAP flush failed");}
      const int result=::posix_fadvise(fd,0,0,POSIX_FADV_DONTNEED);::close(fd);
      if(result)RCLCPP_WARN(get_logger(),"MCAP cache release hint failed: %d",result);
    }
  }
  void write_loop(){
    try {
      fs::create_directories(output_.parent_path());
      rosbag2_cpp::Writer writer;rosbag2_storage::StorageOptions storage;storage.uri=output_.string();storage.storage_id="mcap";storage.max_cache_size=0;
      writer.open(storage,rosbag2_cpp::ConverterOptions{"cdr","cdr"});
      for(auto& s:sources_){rosbag2_storage::TopicMetadata meta;meta.name=s["topic"];meta.type=s["msg_type"];meta.serialization_format="cdr";meta.offered_qos_profiles=offered_qos_.at(meta.name);writer.create_topic(meta);}
      while(true){Item item;
        {std::unique_lock<std::mutex> lock(mutex_);cv_.wait(lock,[this]{return finish_||!queue_.empty();});
          if(queue_.empty()&&finish_)break;
          item=std::move(queue_.front());queue_.pop_front();queued_bytes_-=item.data->size();}
        auto bytes=item.data->size();auto write_start=mono();writer.write(std::move(item.data),item.topic,item.type,rclcpp::Time(item.time));
        {std::lock_guard<std::mutex> lock(mutex_);++counts_[item.topic];written_bytes_+=bytes;topic_bytes_[item.topic]+=bytes;write_max_ms_=std::max(write_max_ms_,(mono()-write_start)/1e6);}
      }
      writer.close();
      release_bag_cache(true);
      J validation=nullptr;
      // New Web requests record directly by default. Frozen legacy jobs keep
      // their original automatic validation semantics.
      const bool verify=request_.value("validate_after_recording",true);
      if(verify){
        {std::lock_guard<std::mutex> lock(mutex_);state_="VALIDATING";persist();}
        validation=validate();release_bag_cache(false);
      }
      J manifest={{"request",request_},{"recording_window",{{"start_ros_ns",start_ros_},{"end_ros_ns",end_ros_},{"start_monotonic_ns",start_},{"end_monotonic_ns",end_}}},
        {"timestamp_source","Hub pipeline PTS mapped to host ROS time; not exposure synchronization"},{"validation",validation}};
      save(output_/"capture_manifest.json",manifest);
      J meta=J::object();for(auto& [topic,entries]:metadata_){meta[topic]=J::array();for(auto& [t,entry]:entries)if(t>=start_ros_&&t<end_ros_)meta[topic].push_back(entry);}
      save(output_/"camera_frame_statistics.json",meta);
      std::lock_guard<std::mutex> lock(mutex_);result_["validation"]=validation;
      result_["validation_performed"]=verify;
      if(!verify&&error_.empty()&&!cancel_&&!interrupted_)
        for(auto& s:sources_)if(counts_[s["topic"].get<std::string>()]==0){error_="选中的话题未写入数据："+s["topic"].get<std::string>();break;}
      state_=interrupted_?"INTERRUPTED":cancel_?"CANCELLED":error_.empty()?"COMPLETED":"FAILED";finished_=true;persist();
    }catch(const std::exception& e){std::lock_guard<std::mutex> lock(mutex_);error_=e.what();state_=interrupted_?"INTERRUPTED":cancel_?"CANCELLED":"FAILED";finished_=true;persist();}
  }
  void tick(){
    std::lock_guard<std::mutex> lock(mutex_);if(!active())return;
    const auto now=mono();
    if(state_=="PREPARING"){
      if(cancel_||!error_.empty()||now-preparing_>10000000000LL){
        state_=cancel_?"CANCELLED":"FAILED";if(error_.empty()&&!cancel_)error_="准备超时：选中话题未持续到达";subs_.clear();meta_subs_.clear();persist();return;
      }
      bool ready=true;for(auto& s:sources_){auto t=s["topic"].get<std::string>();ready&=last_rx_.count(t)&&(t=="/tf_static"||now-last_rx_[t]<2000000000LL);}
      if(!ready)ready_since_=0;else if(!ready_since_){ready_since_=now;warm_bytes_=0;}
      if(ready_since_&&now-ready_since_>=2000000000LL){
        std::ifstream memory("/proc/meminfo");std::string key,line;uint64_t available_kib=0;
        while(memory>>key){if(key=="MemAvailable:"){memory>>available_kib;break;}std::getline(memory,line);}
        if(available_kib*1024<limit_+2ULL*1024*1024*1024){error_="可用内存不足以容纳有界写盘队列";return;}
        const auto space=fs::space(root_).available;
        const auto required=reserve_+uint64_t(1.5*warm_bytes_*duration_/((now-ready_since_)/1e9));
        if(space<required){error_="磁盘空间不足：需保留 5 GiB 和预计采集容量";return;}
        start_=now;end_=now+int64_t(duration_*1e9);start_ros_=wall();end_ros_=start_ros_+int64_t(duration_*1e9);state_="RUNNING";
        for(auto& [t,item]:latched_){item.time=start_ros_;queue_.push_back(item);queued_bytes_+=item.data->size();++received_[t];}
        writer_thread_=std::thread([this]{write_loop();});
      }
    }else if(state_=="RUNNING"||state_=="DRAINING"){
      // Callback scheduling age is not source-frame loss. A busy executor can
      // still have a complete reliable DDS backlog. Display a waiting hint,
      // then judge the actual source timestamps/counts after draining instead
      // of prematurely destroying subscriptions and creating missing frames.
      if(fs::space(root_).available<reserve_)error_="剩余空间低于保留容量，录制提前结束";
      if(std::abs((wall()-start_ros_)-(now-start_))>100000000LL)error_="录制期间系统时间发生跳变";
      if(now>=end_)state_="DRAINING";
      // Reliable JPEG and frame-evidence streams may have different backlogs.
      // Wait until BOTH have passed the window; a fixed grace period alone
      // can discard queued evidence even when every JPEG was recorded.
      const bool verify=request_.value("validate_after_recording",true);
      bool drained=now>=end_+(verify?100000000LL:0LL);
      for(auto& s:sources_)if(verify&&s.contains("metadata_topic")){
        const auto t=s.at("topic").get<std::string>();
        drained=drained&&last_image_stamp_[t]>=end_ros_+100000000LL&&last_publication_stamp_[t]>=end_ros_+100000000LL;
      }
      if(!drained&&now>end_+10000000000LL)error_="录制窗口结束后，相机图像或逐帧统计未及时排空";
      if(!finish_&&(cancel_||!error_.empty()||drained)){subs_.clear();meta_subs_.clear();state_="DRAINING";stopped_=std::min(now,end_);finish_=true;cv_.notify_one();}
    }
    persist();
  }
public:
  SelectedCapture():Node("teaching_selected_capture"){
    jobs_=declare_parameter<std::string>("job_root","/tmp/teaching_bag_manager");root_=declare_parameter<std::string>("allowed_output_root","/tmp/teaching_selected_data");
    fs::create_directories(root_);for(auto n:{"requests-v2","results-v2","cancel-v2"})fs::create_directories(jobs_/n);
    lock_fd_=::open((jobs_/"capture-v2.lock").c_str(),O_CREAT|O_RDWR,0600);
    if(lock_fd_<0||::flock(lock_fd_,LOCK_EX|LOCK_NB)!=0)throw std::runtime_error("another recorder owns this job directory");
    for(int i=0;i<6;++i){allow_["/camera"+std::to_string(i)+"/image_raw"]="sensor_msgs/msg/Image";allow_["/camera"+std::to_string(i)+"/image_raw/compressed"]="sensor_msgs/msg/CompressedImage";}
    allow_["/rslidar_points"]="sensor_msgs/msg/PointCloud2";allow_["/sensing/lidar/top/concatenated/pointcloud"]="sensor_msgs/msg/PointCloud2";
    allow_["/sensing/imu/imu_data"]="sensor_msgs/msg/Imu";allow_["/rtk_nav_fix_data"]="sensor_msgs/msg/NavSatFix";allow_["/from_can_bus"]="can_msgs/msg/Frame";allow_["/tf"]="tf2_msgs/msg/TFMessage";allow_["/tf_static"]="tf2_msgs/msg/TFMessage";
    std::vector<std::string> names,types;for(const auto& [name,type]:allow_){names.push_back(name);types.push_back(type);}
    names=declare_parameter<std::vector<std::string>>("allowed_topics",names);
    types=declare_parameter<std::vector<std::string>>("allowed_types",types);
    if(names.empty()||names.size()!=types.size())throw std::runtime_error("invalid capture catalogue parameters");
    allow_.clear();for(size_t i=0;i<names.size();++i){if(!allow_.emplace(names[i],types[i]).second)throw std::runtime_error("duplicate catalogue topic");}
    status_write_delay_ms_=std::clamp<int64_t>(declare_parameter<int>("status_write_delay_ms",0),0,5000);
    discovery_timer_=create_wall_timer(std::chrono::seconds(1),[this]{
      J sources=J::object();for(const auto& [topic,type]:allow_)sources[topic]=count_publishers(topic);
      try{queue_status(jobs_/"sources-v2.json",{{"updated_ns",wall()},{"publishers",sources}});}catch(const std::exception& e){RCLCPP_WARN(get_logger(),"discovery: %s",e.what());}
    });
    recover();
    service_=create_service<Command>("/teaching/capture/v2/control",[this](Command::Request::SharedPtr req,Command::Response::SharedPtr res){
      std::lock_guard<std::mutex> lock(mutex_);
      try{
        if(req->action=="start")begin(req->job_id);
        else if(req->action=="cancel"){if(req->job_id!=job_||!active())throw std::runtime_error("任务不在运行中");cancel_=true;}
        else if(req->action!="status")throw std::runtime_error("unknown action");
        auto path=jobs_/"results-v2"/(req->job_id+".result.json");
        if(!std::regex_match(req->job_id,std::regex("[a-f0-9]{32}")))throw std::runtime_error("invalid job id");
        res->status_json=fs::exists(path)?read_json(path).dump():"{}";res->accepted=true;
      }catch(const std::exception& e){res->message=e.what();res->accepted=false;}
    });
    timer_=create_wall_timer(std::chrono::milliseconds(100),[this]{try{tick();}catch(const std::exception& e){
      std::lock_guard<std::mutex> lock(mutex_);error_=std::string("采集控制异常：")+e.what();
      subs_.clear();meta_subs_.clear();finish_=true;cv_.notify_one();
      if(state_=="PREPARING")state_="FAILED";
      try{persist();}catch(const std::exception&){}
      RCLCPP_ERROR(get_logger(),"capture tick: %s",e.what());
    }});
    status_thread_=std::thread([this]{status_loop();});
  }
  ~SelectedCapture(){
    {std::lock_guard<std::mutex> lock(mutex_);if(active()){error_="录包服务退出，任务中断";cancel_=false;interrupted_=true;finish_=true;
      if(state_=="PREPARING"){state_="INTERRUPTED";persist();}
    }cv_.notify_one();}
    if(writer_thread_.joinable())writer_thread_.join();
    {std::lock_guard<std::mutex> lock(status_mutex_);status_stopping_=true;status_cv_.notify_one();}
    if(status_thread_.joinable())status_thread_.join();
    if(lock_fd_>=0)::close(lock_fd_);
  }
};
int main(int argc,char** argv){rclcpp::init(argc,argv);rclcpp::spin(std::make_shared<SelectedCapture>());rclcpp::shutdown();}
