// Headless EXP05 evidence extraction; only the training invocation fits an extrinsic.
// Validation invokes the detector with frozen intrinsics and board geometry.
#include "data_preprocess.hpp"
#include "lidar_detect.hpp"
#include <opencv2/aruco.hpp>
#include "aruco_compat.hpp"
#include <nlohmann/json.hpp>
#include <filesystem>
#include <set>

using json = nlohmann::json;
struct TargetMissing : std::runtime_error { using std::runtime_error::runtime_error; };

int main(int argc, char **argv) {
  rclcpp::init(argc, argv);
  std::string output_path;
  try {
    auto node = std::make_shared<rclcpp::Node>("teaching_detect");
    Params p = loadParameters(node);
    output_path=p.output_path;
    auto data = std::make_shared<DataPreprocess>(p);
    if (data->img_input_.empty() || data->cloud_input_->empty())
      throw std::runtime_error("Empty or unreadable image/point cloud");
    cv::Mat K = (cv::Mat_<double>(3,3) << p.fx,0,p.cx,0,p.fy,p.cy,0,0,1);
    cv::Mat D = (cv::Mat_<double>(1,5) << p.k1,p.k2,p.p1,p.p2,0);
    auto dictionary = fast_calib_aruco::dictionary();
    std::vector<std::vector<cv::Point3f>> corners3d(4);
    std::vector<int> expected{1,2,4,3};
    for (int i=0;i<4;i++) {
      int sx = i%3==0 ? -1:1, sy = i<2 ? 1:-1;
      for (int j=0;j<4;j++)
        corners3d[i].emplace_back(sx*p.delta_width_qr_center+(j%3==0?-1:1)*p.marker_size/2,
                                 sy*p.delta_height_qr_center+(j<2?1:-1)*p.marker_size/2,0);
    }
    auto board = fast_calib_aruco::board(corners3d,dictionary,expected);
    auto detector = cv::makePtr<cv::aruco::DetectorParameters>();
    detector->cornerRefinementMethod = cv::aruco::CORNER_REFINE_SUBPIX;
    std::vector<int> raw_ids, ids;
    std::vector<std::vector<cv::Point2f>> raw_corners, corners;
    cv::aruco::detectMarkers(data->img_input_,dictionary,raw_corners,raw_ids,detector);
    std::set<int> seen;
    for (size_t i=0;i<raw_ids.size();i++) {
      if (std::find(expected.begin(),expected.end(),raw_ids[i])==expected.end()) continue;
      if (!seen.insert(raw_ids[i]).second) throw std::runtime_error("Duplicate ArUco ID");
      ids.push_back(raw_ids[i]); corners.push_back(raw_corners[i]);
    }
    if (ids.size()<3) throw std::runtime_error("At least three specified ArUco markers are required");
    cv::Vec3d rvec, tvec;
    if (cv::aruco::estimatePoseBoard(corners,ids,board,K,D,rvec,tvec)<3 || tvec[2]<=0)
      throw std::runtime_error("Invalid camera board pose");
    cv::Mat R;
    cv::Rodrigues(rvec,R);
    json result;
    result["schema_version"]=1;
    result["marker_ids"]=ids;
    result["corner_count"]=4*ids.size();
    result["board_translation_m"]={tvec[0],tvec[1],tvec[2]};
    result["board_normal"]={R.at<double>(0,2),R.at<double>(1,2),R.at<double>(2,2)};
    result["image_size"]={data->img_input_.cols,data->img_input_.rows};
    double squared=0;
    for (size_t i=0;i<ids.size();i++) {
      int idx=std::distance(expected.begin(),std::find(expected.begin(),expected.end(),ids[i]));
      std::vector<cv::Point2f> projected;
      cv::projectPoints(corners3d[idx],rvec,tvec,K,D,projected);
      for (int j=0;j<4;j++) {
        squared+=cv::norm(projected[j]-corners[i][j])*cv::norm(projected[j]-corners[i][j]);
        result["observed_corners"].push_back({{"id",ids[i]},{"corner",j},{"xy",{corners[i][j].x,corners[i][j].y}}});
      }
    }
    result["camera_reprojection_rms_px"]=std::sqrt(squared/(4*ids.size()));
    pcl::PointCloud<pcl::PointXYZ>::Ptr camera(new pcl::PointCloud<pcl::PointXYZ>), lidar(new pcl::PointCloud<pcl::PointXYZ>);
    for (int i=0;i<4;i++) {
      cv::Mat point=(cv::Mat_<double>(3,1) << (i%3==0?-1:1)*p.delta_width_circles/2,
                     (i<2?1:-1)*p.delta_height_circles/2,0);
      cv::Mat transformed=R*point;
      camera->emplace_back(transformed.at<double>(0)+tvec[0],transformed.at<double>(1)+tvec[1],transformed.at<double>(2)+tvec[2]);
    }
    LidarDetect detect(node,p);
    if (data->lidarType()==LiDARType::Solid) detect.detect_solid_lidar(data->cloud_input_,lidar);
    else if (data->lidarType()==LiDARType::Mech) detect.detect_mech_lidar(data->cloud_input_,lidar);
    if (lidar->size()!=4) throw TargetMissing("Exactly four measured LiDAR centers are required");
    pcl::PointCloud<pcl::PointXYZ>::Ptr cam_sorted(new pcl::PointCloud<pcl::PointXYZ>), lidar_sorted(new pcl::PointCloud<pcl::PointXYZ>);
    sortPatternCenters(camera,cam_sorted,"camera");
    sortPatternCenters(lidar,lidar_sorted,"lidar",p.lidar_camera_yaw_deg);
    for (int i=0;i<4;i++) {
      const auto &a=cam_sorted->at(i), &b=lidar_sorted->at(i);
      if (!std::isfinite(a.x+a.y+a.z+b.x+b.y+b.z)) throw std::runtime_error("Non-finite center");
      result["camera_centers_m"].push_back({a.x,a.y,a.z});
      result["lidar_centers_m"].push_back({b.x,b.y,b.z});
      result["center_ids"].push_back(i);
    }
    // Correspondence is determined by the fixed mount orientation, never a candidate transform.
    result["correspondence"]="fixed_mount_clockwise_v1";
    if (node->declare_parameter<bool>("solve_extrinsic",false)) {
      // The existing FAST-Calib solver: least-squares rigid registration by SVD.
      // Keep the registration in double precision so the exported rotation remains
      // orthonormal to the backend's 1e-6 integrity tolerance.
      Eigen::Matrix4d transform;
      pcl::registration::TransformationEstimationSVD<pcl::PointXYZ,pcl::PointXYZ,double> svd;
      svd.estimateRigidTransformation(*lidar_sorted,*cam_sorted,transform);
      for (int row=0;row<4;row++) {
        json values=json::array();
        for (int col=0;col<4;col++) values.push_back(transform(row,col));
        result["T_camera_optical_lidar"].push_back(values);
      }
    }
    auto output=std::filesystem::path(p.output_path);
    std::filesystem::create_directories(output);
    cv::Mat annotated=data->img_input_.clone();
    cv::aruco::drawDetectedMarkers(annotated,corners,ids);
    cv::drawFrameAxes(annotated,K,D,rvec,tvec,.2);
    if (!cv::imwrite((output/"detection.png").string(),annotated)) throw std::runtime_error("Failed to save detection image");
    std::ofstream points(output/"points.bin",std::ios::binary);
    const size_t stride=std::max<size_t>(1,(data->cloud_input_->size()+129999)/130000);
    for (size_t i=0;i<data->cloud_input_->size();i+=stride) {
      const auto &q=data->cloud_input_->at(i);
      if (!std::isfinite(q.x+q.y+q.z)) continue;
      float xyz[3]={q.x,q.y,q.z}; points.write(reinterpret_cast<char*>(xyz),sizeof(xyz));
    }
    points.close();
    if (!points) throw std::runtime_error("Failed to save preview cloud");
    std::ofstream out(output/"detection.json");
    out << result.dump(2); out.close();
    if (!out) throw std::runtime_error("Failed to save structured detection");
    rclcpp::shutdown(); return 0;
  } catch (const std::exception &e) {
    if (!output_path.empty()) {
      std::filesystem::create_directories(output_path);
      std::ofstream failure(std::filesystem::path(output_path)/"failure.json");
      failure << json({{"code",dynamic_cast<const TargetMissing*>(&e)?"TARGET_NOT_FOUND":"DETECTION_FAILED"},{"message",e.what()}}).dump();
    }
    std::cerr << "Teaching detection failed: " << e.what() << std::endl;
    rclcpp::shutdown(); return 2;
  }
}
