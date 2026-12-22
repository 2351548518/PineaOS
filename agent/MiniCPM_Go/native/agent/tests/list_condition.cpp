#include "../verification/list_condition.hpp"
#include <cassert>
using native_agent::runtime70::asksListBranch;
using native_agent::runtime70::listBranch;
using List = std::vector<std::string>;

int main() {
    const List labels{"蓝", "白", "红", "淡紫", "AI Mix"};
    for (auto s :
         {"若第一项是蓝", "若列表中的第一行不是白，就下一站，否则回去",
          "如果选项列表里倒数第二项叫淡紫则继续", "假如第 2 个选项的名称等于白的话，就查看下一个",
          "先查看菜单，若菜单中包含红，就走甲，否则走乙", "如果模式列表的最后一个模式是 AI Mix",
          "若列表里的最后1项就是AI Mix", "若首项=蓝", "如果第5个选项≠蓝", "若列表中有蓝",
          "如果看到的菜单中的第3项为红，下一步就切换到左侧，否则切换到右侧"}) {
        assert(asksListBranch(s));
        assert(listBranch(s, labels) == 0);
    }
    for (auto s : {"如果最后一项是蓝", "假如第二个选项不等于白", "若第1行的标签是 AI Mix",
                   "若列表中没有白", "若倒数第 3 项不是红", "如果首个模式不是蓝"}) {
        assert(asksListBranch(s));
        assert(listBranch(s, labels) == 1);
    }
    for (auto s : {"若第0项是白",
                   "如果第六项是蓝",
                   "若倒数第7项是蓝",
                   "若第2147483648项是白",
                   "若第一项是蓝，第二项是白，就继续",
                   "如果首项是蓝或红",
                   "若最后一项是蓝，否则如果第一项是红",
                   "若第一项是蓝，且有其他选项",
                   "如果列表里有蓝，或是没有其他颜色",
                   "如果第二项是白，并且第三项是红",
                   "若第一项是蓝，或者第二项不是白",
                   "若第一项是蓝或",
                   "若第一项是蓝，其他条件也满足的话就继续",
                   "若第 1 2 项是白",
                   "若第一项是蓝？",
                   "如果第十十项是蓝",
                   "如果第二项是",
                   "若第3项是红色",
                   "如果第三行选项是红的同义词",
                   "例如若第一项是蓝",
                   "「若第二项是白」",
                   "如果第一项是“蓝”",
                   "若第一项是蓝且",
                   "若第01项是白",
                   "如果第一项不是红并且最后一项为白",
                   "如果第一项是蓝，或第二项为白",
                   "若第一项是淡",
                   "若列表中含有蓝或白",
                   "如果第一个选项是红，最后一个是蓝",
                   "若第一项是蓝，排除灰色"}) {
        assert(asksListBranch(s));
        assert(listBranch(s, labels) == -1);
    }
    for (auto s :
         {"", "若模式数量至少为2", "如果选项总数等于3，第二站去甲，否则去乙",
          "如果标题是蓝就打开另一个应用", "读取列表第一项", "如果第2个应用打开成功", "若模式是白"}) {
        assert(!asksListBranch(s));
        assert(listBranch(s, labels) == -1);
    }
    for (auto x : {List{}, List{""}, List{"蓝", ""}, List{"蓝", "蓝"}, List{"蓝", "红\n紫"}})
        assert(listBranch("若第一项是蓝", x) == -1);
    List longer(30);
    for (size_t i = 0; i < longer.size(); ++i)
        longer[i] = "颜色" + std::to_string(i + 1);
    assert(listBranch("如果第二十一项是颜色21", longer) == 0);
    assert(listBranch("若倒数第十项是颜色21", longer) == 0);
    assert(listBranch("如果第3项是淡紫", labels) == 1);
    assert(listBranch("如果第3项是淡紫", {"蓝", "白", "淡紫", "红", "AI Mix"}) == 0);
}
