// EXP03 offline adapter. Only the trusted worker constructs paths and arguments.
#include <pcl/point_types.h>
#include <pcl/point_cloud.h>
#include <pcl/filters/random_sample.h>
#include <pcl/filters/statistical_outlier_removal.h>
#include <pcl/filters/radius_outlier_removal.h>
#include <fstream>
#include <iostream>
#include <cmath>
#include <algorithm>
#include <limits>
using Cloud = pcl::PointCloud<pcl::PointXYZI>;
int main(int argc, char **argv) {
  try {
    if (argc != 8) throw std::runtime_error("mode input output removed parameter1 parameter2 seed required");
    std::ifstream in(argv[2],std::ios::binary | std::ios::ate);
    if(!in) throw std::runtime_error("input missing");
    const auto size=in.tellg();
    if(size<0 || size % 16 != 0) throw std::runtime_error("invalid XYZI input");
    in.seekg(0); auto cloud=Cloud::Ptr(new Cloud); float v[4];
    while(in.read(reinterpret_cast<char*>(v),16)) {
      for(float f:v) if(!std::isfinite(f)) throw std::runtime_error("nonfinite input");
      pcl::PointXYZI p; p.x=v[0];p.y=v[1];p.z=v[2];p.intensity=v[3];cloud->push_back(p);
    }
    std::vector<int> indices;
    const auto mode=std::string(argv[1]); const double a=std::stod(argv[5]),b=std::stod(argv[6]);
    if(!std::isfinite(a)||!std::isfinite(b)||a<=0) throw std::runtime_error("invalid parameter");
    if(!cloud->empty()) {
      if(mode=="random") {
        pcl::RandomSample<pcl::PointXYZI> filter; filter.setSeed(std::stoul(argv[7]));
        filter.setSample(std::min(static_cast<size_t>(a),cloud->size())); filter.setInputCloud(cloud);filter.filter(indices);
      } else if(mode=="statistical") {
        if(cloud->size()<=static_cast<size_t>(a)) throw std::runtime_error("INSUFFICIENT_NEIGHBORS");
        pcl::StatisticalOutlierRemoval<pcl::PointXYZI> f; f.setInputCloud(cloud); f.setMeanK(a);f.setStddevMulThresh(b); f.filter(indices);
      } else if(mode=="radius") {
        pcl::RadiusOutlierRemoval<pcl::PointXYZI> f;f.setInputCloud(cloud);f.setRadiusSearch(a);f.setMinNeighborsInRadius(b);f.filter(indices);
      } else throw std::runtime_error("unsupported mode");
    }
    std::sort(indices.begin(),indices.end()); // Stable source order and exact intensity.
    std::ofstream out(argv[3],std::ios::binary), removed(argv[4],std::ios::binary);
    if(!out||!removed) throw std::runtime_error("cannot open output");
    size_t next=0;
    for(size_t i=0;i<cloud->size();i++) {
      auto &p=(*cloud)[i]; float row[4]={p.x,p.y,p.z,p.intensity};
      bool keep=next<indices.size() && indices[next]==static_cast<int>(i);
      (keep?out:removed).write(reinterpret_cast<char*>(row),16); if(keep)next++;
    }
    if(!out||!removed) throw std::runtime_error("output write failed");
    return 0;
  } catch(const std::exception&e) {std::cerr<<e.what()<<std::endl;return 1;}
}
