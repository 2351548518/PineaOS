"""Generate the SDK T9 index from the MiniCPM Go ICU/GB2312 character table."""

from pathlib import Path
import argparse

SDK = Path(__file__).resolve().parents[1]
SOURCE = SDK.parents[1] / "agent/MiniCPM_Go/app/ui/chat/pinyin.txt"
INDEX = SDK.parent / "PineaInput/src/ime/pinyin.txt"
# Syllables and first candidates prioritized for typing on the device.
# Others follow the base character table's order.
PRIORITY = """wo 我握窝
ni 你拟尼泥
hao 好号浩毫
de 的得
shi 是试时识事十市使士视室式实师史食示适石始世势诗
ta
le
zai 在再载灾
you 有右又由友优游油邮
zhe 这着者折
bu 不部布步
mei 没每美妹梅煤眉
wen 文问温闻稳纹
zhong 中种重终钟众忠
guo 国过
kai 开凯
da 大打达
xian 先现线显限县鲜
xiao 小笑消校晓效销
xia 下夏吓霞峡虾
shang 上商伤尚赏
xie 谢写些协斜鞋
zuo 做作左坐昨座
ji 机记几及级计基极技集即际济辑继击急鸡既己
xi 西系喜息希习细洗吸戏析席
miao 秒喵描妙苗瞄庙
mi 米密迷秘蜜谜幂
shou 手收首受守售
dian 点电店典垫殿
hua 话花画华化划滑
ren 人任认仁忍
bei 被北备背
ban 板半办版班般搬伴
ge 个各歌哥格隔革
gong 工公共功供攻弓
zu 组足族祖租
qing 请清情青轻庆晴
ke 可科客课刻克壳颗
ma 吗码马妈嘛
me
men 们
xin 新心信辛芯欣
xiang 想向相像象响项香箱乡享
zi 子字自资紫仔姿
zhao 照找招赵
jian 间件见建键简检剪减监尖坚健箭
jiu 就九久酒旧救
yu 于与语预雨鱼玉遇余育域
yong 用永勇拥泳
yue 月越约阅跃
yin 音因引印银隐阴饮
liang 量亮两良凉梁
lian 连联脸练恋链
li 理里力利立李离例历礼丽粒
liao 聊料疗
liu 流六留刘柳
kan 看刊砍
zhi 知只值制之指至直置质智支志纸职致址
neng
yao 要摇药邀咬
di 第低底滴帝弟抵
tian 天田填
ming 明名命鸣铭
zhu 主住注助祝朱竹煮猪珠诸
ben 本奔笨
qi 起期其器气七启奇企骑汽齐
quan 全权圈犬泉劝
ping 平屏评苹瓶凭
shu 书数输属树术熟鼠述束
ru 入如乳
wang 网王往望忘亡旺
wan 完万晚玩湾弯丸
jia 家加价假架佳甲夹驾
jiao 教交叫较角脚焦胶
she 设社摄射舍蛇
tou 头投透
guan 关管观官馆惯冠
fan 返反饭翻凡范烦番繁泛
hui 回会汇灰绘惠挥恢毁
huan 欢换环缓幻患
huang 黄晃皇
suo 所锁缩索
ting 听停庭厅挺亭
chi 吃持迟赤齿尺池
deng 等灯登邓凳
fei 非飞费废肺肥
jiang 将讲江降奖浆
he 和合河何喝核盒
yi 一以已意易议移衣义依医艺译亿异疑
ci 次此词辞磁刺
fa 发法罚伐乏
lu 录路露陆鹿
qiang 强墙枪抢腔"""
KEYPAD = str.maketrans("abcdefghijklmnopqrstuvwxyz", "22233344455566677778889999")


def render():
    table = dict(line.split() for line in SOURCE.read_text("utf8").splitlines())
    preferred = dict(line.partition(" ")[::2] for line in PRIORITY.splitlines())
    result = []
    for key in dict.fromkeys([*preferred, *sorted(table)]):
        first = preferred.get(key, "")
        if not set(first) <= set(table[key]) or len(first) != len(set(first)):
            raise ValueError(f"Check candidate priority for {key}")
        chars = first + "".join(c for c in table[key] if c not in first)
        result.append(f"{key} {key.translate(KEYPAD)} {chars}\n")
    return "".join(result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true", help="regenerate the checked-in SDK index")
    args = cli.parse_args()
    output = render().replace("\n", "\r\n").encode("utf8")
    if args.write:
        INDEX.write_bytes(output)
    elif INDEX.read_bytes() != output:
        raise SystemExit("Stale SDK pinyin index. Review the base table, then run with --write.")
    print(f"Verified {len(output.splitlines())} syllables")
