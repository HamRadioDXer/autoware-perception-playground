#include <string>

#include "gtest/gtest.h"
#include "teaching_bag_manager/dataset_policy.hpp"

using teaching_bag_manager::is_valid_dataset_name;

TEST(DatasetPolicy, AcceptsControlledLeafNames)
{
  EXPECT_TRUE(is_valid_dataset_name("exp01_student_20260812"));
  EXPECT_TRUE(is_valid_dataset_name("A-1"));
  EXPECT_TRUE(is_valid_dataset_name(std::string(64U, 'a')));
}

TEST(DatasetPolicy, RejectsPathsAndShellSyntax)
{
  EXPECT_FALSE(is_valid_dataset_name(""));
  EXPECT_FALSE(is_valid_dataset_name("../escape"));
  EXPECT_FALSE(is_valid_dataset_name("nested/path"));
  EXPECT_FALSE(is_valid_dataset_name("$(touch_bad)"));
  EXPECT_FALSE(is_valid_dataset_name("name with space"));
  EXPECT_FALSE(is_valid_dataset_name("-leading"));
  EXPECT_FALSE(is_valid_dataset_name(std::string(65U, 'a')));
}
