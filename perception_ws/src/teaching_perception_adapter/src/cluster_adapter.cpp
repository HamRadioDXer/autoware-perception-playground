#include <rclcpp/rclcpp.hpp>
#include <autoware/euclidean_cluster/voxel_grid_based_euclidean_cluster.hpp>
#include <autoware/shape_estimation/model/bounding_box.hpp>
#include <pcl_conversions/pcl_conversions.h>
// Geometry-only clusters remain UNKNOWN. Bounding-box fitting must not imply CAR.
class Adapter : public rclcpp::Node {
  std::unique_ptr<autoware::euclidean_cluster::VoxelGridBasedEuclideanCluster> cluster_;
  rclcpp::Publisher<tier4_perception_msgs::msg::DetectedObjectsWithFeature>::SharedPtr pub_;
  rclcpp::Subscription<sensor_msgs::msg::PointCloud2>::SharedPtr sub_;
public:
  Adapter():Node("exp06_cluster") {
    cluster_=std::make_unique<autoware::euclidean_cluster::VoxelGridBasedEuclideanCluster>(false,declare_parameter("min_points",10),declare_parameter("tolerance",0.7),declare_parameter("voxel_size",0.3),1,65,10,800);
    pub_=create_publisher<tier4_perception_msgs::msg::DetectedObjectsWithFeature>("/exp06/clusters",10);
    sub_=create_subscription<sensor_msgs::msg::PointCloud2>("/exp06/nonground",rclcpp::SensorDataQoS(),[this](sensor_msgs::msg::PointCloud2::ConstSharedPtr cloud){
      tier4_perception_msgs::msg::DetectedObjectsWithFeature result;
      cluster_->cluster(cloud,result); result.header=cloud->header;
      autoware::shape_estimation::model::BoundingBoxShapeModel fitter;
      for(auto & item:result.feature_objects){
        pcl::PointCloud<pcl::PointXYZ> points; pcl::fromROSMsg(item.feature.cluster,points);
        fitter.estimate(points,item.object.shape,item.object.kinematics.pose_with_covariance.pose);
        item.object.classification.clear();
        autoware_perception_msgs::msg::ObjectClassification c;c.label=c.UNKNOWN;c.probability=1.;item.object.classification.push_back(c);
      }
      pub_->publish(result);
    });
  }
};
int main(int argc,char **argv){rclcpp::init(argc,argv);rclcpp::spin(std::make_shared<Adapter>());rclcpp::shutdown();}
