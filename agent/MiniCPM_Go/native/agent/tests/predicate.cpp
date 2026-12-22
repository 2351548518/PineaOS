#include "../verification/predicate.hpp"
#include <cassert>
using native_agent::runtime68::compareCount;
int main() {
    for (auto op : {"大于", "多于", "超过", ">"}) {
        auto s = std::string("如果选项") + op + "五个，就去甲，否则去乙";
        assert(compareCount(s, 6) == 0 && compareCount(s, 5) == 1 && compareCount(s, 4) == 1);
    }
    for (auto op : {"不少于", "不低于", "至少", "大于等于", ">=", "≥"}) {
        auto s = std::string("若模式总数") + op + " 6 则去甲";
        assert(compareCount(s, 5) == 1 && compareCount(s, 6) == 0 && compareCount(s, 7) == 0);
    }
    for (auto op : {"不超过", "至多", "最多", "不多于", "小于等于", "≤"}) {
        auto s = std::string("如果当前列表中的可见条目数") + op + "十二项";
        assert(compareCount(s, 11) == 0 && compareCount(s, 12) == 0 && compareCount(s, 13) == 1);
    }
    assert(compareCount("若模式少于两种", 2) == 1);
    assert(compareCount("如果菜单里的选项少于二十三", 22) == 0);
    assert(compareCount("若选项数不等于十", 10) == 1);
    assert(compareCount("若选项数不是十", 11) == 0);
    assert(compareCount("若可见选项正好是零", 2) == 1);
    assert(compareCount("假如选项正好有二十个", 20) == 0);
    for (int n : {0, -1})
        assert(compareCount("如果选项少于五个", n) == -1);
    for (auto s : {"如果选项大于5 6",
                   "如果选项多于五，六个",
                   "",
                   "模式有三个",
                   "如果温度低于六",
                   "如果选项大于三且小于五",
                   "如果选项多于五个，或有其他条件",
                   "如果选项多于五个，否则若选项少于三个",
                   "如果不含已选的选项多于五个",
                   "除去第一行，如果模式超过五",
                   "「如果模式少于五」",
                   "如果选项不少于五至六项",
                   "如果选项大于5.5",
                   "如果选项大于5或6",
                   "如果选项大于2147483648",
                   "如果选项不超过五六个",
                   "如果选项大于-1",
                   "如果选项多于五个以上",
                   "若模式数不大于五个，且有一项可用",
                   "若模式数不是不低于五个",
                   "若模式数大于五？"})
        assert(compareCount(s, 6) == -1);
}
