#ifndef TEACHING_BAG_MANAGER__DATASET_POLICY_HPP_
#define TEACHING_BAG_MANAGER__DATASET_POLICY_HPP_

#include <cctype>
#include <string>

namespace teaching_bag_manager
{

inline bool is_valid_dataset_name(const std::string & name)
{
  if (name.empty() || name.size() > 64U ||
    !std::isalnum(static_cast<unsigned char>(name.front())))
  {
    return false;
  }
  for (const unsigned char character : name) {
    if (!std::isalnum(character) && character != '_' && character != '-') {
      return false;
    }
  }
  return true;
}

}  // namespace teaching_bag_manager

#endif  // TEACHING_BAG_MANAGER__DATASET_POLICY_HPP_
