# PineaInput

[输入法](src/ime.rs)用统一的状态管理中文九键、中文全键、英文和符号。它使用 [PineaUI](../PineaUI/README.md) 渲染。[HID](src/hid_keys.rs) 只在输入页获焦时读取按键。在敏感字段关闭蓝牙粘贴，在密码字段设置 secret。

[索引生成器](../PineaSDK/tools/pinyin_index.py)从 MiniCPM Go 的基础拼音表构造索引。词组另存于 [phrases.txt](src/ime/phrases.txt)。二者按原始字节编入程序。修改后需重新验证使用它们的应用和 Agent。

~~~sh
python -IB -X utf8 frameworks/PineaSDK/tools/pinyin_index.py
cargo check --locked --offline --all-targets --target aarch64-unknown-linux-gnu -p pinea-input
~~~
