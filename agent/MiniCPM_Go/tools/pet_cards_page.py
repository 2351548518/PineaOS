"""Build a self-contained, offline display for the same diagnostic cards used on the NPU."""

import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from pet_cards import generate, COLORS


def build():
    import cv2

    folder = ROOT / "build/pet-preview"
    generate(folder)
    qr = cv2.QRCodeEncoder_create().encode("PINEAPET")
    cv2.imwrite(str(folder / "qr.png"), cv2.resize(qr, (400, 400), interpolation=cv2.INTER_NEAREST))
    entries = [
        ("文字拾取", "pet-hello", "让 HELLO 横向居中，保持两秒。"),
        ("寻找方块码", "pet-tag", "镜头里要有完整白边，目标是编号 23。"),
        ("条码侦探", "pet-ean13", "把条形码完整放入横框，玩法只显示内容类别。"),
        ("二维码定位", "qr", "也可以试试「扫码侦探」。这是本地生成的纯文本码。"),
    ]
    buttons = []
    slides = []
    for i, (name, stem, hint) in enumerate(entries):
        data = base64.b64encode((folder / (stem + ".png")).read_bytes()).decode()
        buttons.append(f'<button data-n="{i}">{name}</button>')
        slides.append(
            f'<section hidden><img width="640" height="480" alt="{name}" src="data:image/png;base64,{data}"><p>{hint}</p></section>'
        )
    for i, (name, rgb) in enumerate(COLORS, 4):
        buttons.append(f'<button data-n="{i}"><i style="background:rgb{rgb}"></i>{name}</button>')
        slides.append(
            f'<section hidden><div class="swatch" style="background:rgb{rgb}"></div><p>魔镜 · 颜色接龙　 {i - 3} / 6　 {name}色　把中央方框对准色块，得分后再切换。</p></section>'
        )
    html = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>探索乐园 · 互动卡片</title><style>
*{box-sizing:border-box}body{margin:auto;max-width:1100px;padding:24px;color:#163b38;background:#f2f6f5;font:17px/1.55 system-ui,sans-serif}
h1{font-size:26px;margin:0 0 6px}small{color:#44635e}main{margin:22px auto;display:grid;grid-template-columns:210px 1fr;gap:24px}
nav{display:grid;align-content:start;gap:8px}button{cursor:pointer;background:white;color:inherit;text-align:left;font:inherit;border:0;padding:8px 16px;border-radius:12px}
button[aria-pressed=true]{color:white;background:#007969}i{display:inline-block;width:18px;height:18px;margin-right:12px;vertical-align:-2px;border-radius:5px}
section{text-align:center;background:white;padding:14px;border-radius:22px;align-self:start}
img,.swatch{display:block;object-fit:contain;margin:auto;width:100%;height:min(65vh,650px);image-rendering:pixelated}p{margin:15px 4px 0}footer{font-size:14px;color:#466660}
@media(max-width:750px){main{grid-template-columns:1fr;gap:12px}nav{display:flex;flex-wrap:wrap}button{font-size:14px;padding:5px 9px}img,.swatch{height:42vh}body{padding:13px}}
</style><h1>探索乐园 · 互动卡片</h1><small>在 MiniCPM Go 打开「宠物 → 探索乐园」，选择同名玩法，开启镜头后对准卡片。</small>
<main><nav>BUTTONS</nav>CARDS</main>
<footer>按 ← → 键换卡。识读有困难时，调整距离或降低屏幕亮度。本页离线工作，无需打开电脑摄像头。</footer>
<script>
const nav=[...document.querySelectorAll("button")], cards=[...document.querySelectorAll("section")];let current=0;
function show(n){current=(n+nav.length)%nav.length;cards.forEach((card,i)=>{card.hidden=i!==current;nav[i].setAttribute("aria-pressed",String(i===current))})}
nav.forEach((btn,i)=>btn.onclick=()=>show(i));document.addEventListener("keydown",ev=>{if(ev.key==="ArrowRight")show(current+1);if(ev.key==="ArrowLeft")show(current-1)});show(0);
</script></html>"""
    (ROOT / "docs/pet-cards.html").write_text(
        html.replace("BUTTONS", "".join(buttons)).replace("CARDS", "".join(slides)), encoding="utf8"
    )


if __name__ == "__main__":
    build()
