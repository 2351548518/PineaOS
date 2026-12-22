#include "../native/agent/verification/admission.hpp"
#include <cassert>
#include <iostream>
int main() {
    using admission::instruction;
    std::string goal = "先读取 rules.txt，再生成 score.txt。然后向 score.txt 追加一行。"
                       "不许猜测输入，也不要跳过读回。";
    assert(instruction(goal, "create", "score.txt"));
    assert(instruction(goal, "append", "score.txt"));
    assert(!instruction(goal, "create", "rules.txt"));
    assert(!instruction(goal, "append", "rules.txt"));
    assert(!instruction(goal, "create", "core.txt"));
    assert(!instruction("创建 ax.txt", "create", "x.txt"));
    assert(!instruction("创建 x.txt.old", "create", "x.txt"));
    assert(!instruction("不要创建 x.txt", "create", "x.txt"));
    assert(!instruction("请创建 x.txt，但不要写入", "create", "x.txt"));
    assert(!instruction("创建 x.txt，不许猜测输入后写入文件", "create", "x.txt"));
    assert(!instruction("DO NOT create x.txt", "create", "x.txt"));
    assert(!instruction("怎么创建 x.txt", "create", "x.txt"));
    assert(!instruction("读取 x.txt，创建 y.txt 后追加", "append", "x.txt"));
    assert(instruction("请创建 note.txt，正文为 orange。然后追加第二行 kiwi。", "append", "note.txt"));
    assert(instruction("请创建一个文件 记录.txt 后读回", "create", "记录.txt"));
    assert(instruction("创建 color.txt，内容为蓝色", "create", "color.txt"));
    assert(!instruction("新建 color.txt", "replace", "color.txt"));
    std::cout << "17 write-intent assertions passed\n";
}
