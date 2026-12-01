"""可行性验证：把厂商数据表 PDF 渲染成图片，让多模态通道读机械载荷参数。

用法：python -X utf8 scripts/probe_datasheet_vlm.py <数据表.pdf>
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pypdfium2 as pdfium

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vision.vlm import VisionError, load_env, vision_json_resilient  # noqa: E402

PROMPT = """这是一张光伏组件厂商数据表的截图。请把图上与**机械载荷 / 机械性能 /
Mechanical Parameters / Mechanical Load / 载荷**有关的原文**逐字抄写**出来，
只输出 JSON：
{
  "lines": ["原样抄写的文本行", "..."],
  "found": true 或 false（图上到底有没有机械载荷这一项）
}
要求：
1. 只抄图上的原文，不要翻译、不要解释、不要把单位换算成别的写法；
2. 数字与单位照抄（例如 "Wind/Snow load: 2400Pa/5400Pa"、"机械载荷 5400 Pa"）；
3. 如果图上没有机械载荷相关内容，lines 填空数组、found 填 false，不要猜。"""


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    pdf_path = Path(sys.argv[1]).resolve()
    out_dir = ROOT / "tmp" / "datasheet" / "pages"
    out_dir.mkdir(parents=True, exist_ok=True)

    document = pdfium.PdfDocument(str(pdf_path))
    print(f"{pdf_path.name}：{len(document)} 页")
    config = load_env()

    for index in range(min(2, len(document))):
        page = document[index]
        image = page.render(scale=2.0).to_pil()
        target = out_dir / f"{pdf_path.stem}-p{index + 1}.png"
        image.save(target)
        print(f"\n--- 第 {index + 1} 页（{image.width}x{image.height}）---")
        started = time.time()
        try:
            data, elapsed, channel = vision_json_resilient(
                target, PROMPT, config=config
            )
            print(f"通道 {channel}，耗时 {elapsed:.1f}s")
            print("  ", data)
            from engine.component_lookup import extract_mechanical_loads

            lines = data.get("lines") or []
            if isinstance(lines, str):
                lines = [lines]
            loads = extract_mechanical_loads("\n".join(str(item) for item in lines))
            print("   代码抽取结果：", loads)
        except VisionError as error:
            print("  识别失败：", str(error)[:200])
        print(f"  （本页总耗时 {time.time() - started:.1f}s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
