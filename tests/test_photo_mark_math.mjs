/**
 * 网页端标注框坐标换算的单测。
 *
 * PDF 那一路由 `tests/test_pdf_marks.py` 做像素级验证（渲染成图片再反查），
 * 网页这一路没有浏览器就跑不了像素级校验，所以把换算抽成
 * `src/lib/photo-utils.ts` 里的纯函数（drawRectFor / markRectFor），
 * 在这里用同样的口径做断言。两边用的是同一个公式：
 *
 *     scale = cover 取 max / contain 取 min
 *     绘制矩形 = 图宽高 × scale，居中留白或裁切
 *     标注框 = 绘制矩形偏移 + bbox × 绘制尺寸
 *
 * 运行：
 *     node --no-warnings tests/test_photo_mark_math.mjs
 */

import { drawRectFor, markRectFor } from "../src/lib/photo-utils.ts";

let failed = 0;

/** 对象按数值逐个比（浮点误差用 tolerance 兜），标量直接比 */
function close(actual, expected, tolerance) {
  if (expected === null || typeof expected !== "object") {
    if (typeof expected === "number") return Math.abs(actual - expected) <= tolerance;
    return actual === expected;
  }
  if (Array.isArray(expected)) {
    return expected.every((item, index) => close(actual[index], item, tolerance));
  }
  if (!actual || typeof actual !== "object") return false;
  const keys = Object.keys(expected);
  return (
    keys.length === Object.keys(actual).length &&
    keys.every((key) => close(actual[key], expected[key], tolerance))
  );
}

function check(name, actual, expected, tolerance = 1e-9) {
  const ok = close(actual, expected, tolerance);
  if (ok) {
    console.log(`[PASS] ${name}: ${JSON.stringify(actual)}`);
  } else {
    console.log(`[FAIL] ${name}: 期望 ${JSON.stringify(expected)}，实际 ${JSON.stringify(actual)}`);
    failed += 1;
  }
}

// 场景一：缩略图固定 4:3 容器里塞一张 3:4 的竖构图（典型手机照片）
// cover 会按宽度铺满、上下裁掉一大截，绘制矩形比容器更"高"
const portraitCover = drawRectFor("cover", 400, 300, 900, 1200);
check("cover / 竖图：缩放取 max", portraitCover.h, 533.3333333333334, 1e-6);
check("cover / 竖图：水平方向不裁", portraitCover.x, 0, 1e-6);
check("cover / 竖图：上下各裁 116.67", portraitCover.y, -116.66666666666663, 1e-6);

// 场景二：同样容器里按 contain 适配，左右留白、图片完整可见
const portraitContain = drawRectFor("contain", 400, 300, 900, 1200);
check("contain / 竖图：缩放取 min", portraitContain.w, 225, 1e-6);
check("contain / 竖图：左右各留白 87.5", portraitContain.x, 87.5, 1e-6);

// 场景三：bbox 映射到绘制矩形（含裁切偏移），而不是容器
const coverRect = drawRectFor("cover", 400, 300, 1600, 1200); // 4:3 照片铺满 4:3 容器，不裁
check("cover / 同比例：绘制矩形等于容器", [coverRect.x, coverRect.y, coverRect.w, coverRect.h], [0, 0, 400, 300]);
const centered = markRectFor([0.25, 0.3, 0.65, 0.45], coverRect);
check("同比例：bbox 直接按比例落在容器里", centered, {
  left: 100,
  top: 90,
  width: 160,
  height: 45,
});

// 场景四：真正会暴露旧 bug 的一组——竖图 cover 之后，bbox 必须带上裁切偏移
const cropped = markRectFor([0.25, 0.3, 0.65, 0.45], portraitCover);
check("竖图 cover：left 带 0 偏移", cropped.left, 100, 1e-6);
check("竖图 cover：top 含 -116.67 的裁切偏移", cropped.top, 43.33333333333337, 1e-6);
check("竖图 cover：高度按绘制尺寸缩放", cropped.height, 79.99999999999999, 1e-6);
// 旧实现（bbox × 容器尺寸）会算成 top=90，与正确值差 46.7 像素
check("旧口径会偏 46.7 像素（证明修复有效）", Math.abs(cropped.top - 90), 46.66666666666663, 1e-6);

// 场景五：contain 留白时同理，left 必须带 87.5 的留白偏移
const letterboxed = markRectFor([0.25, 0.3, 0.65, 0.45], portraitContain);
check("竖图 contain：left 含 87.5 留白偏移", letterboxed.left, 143.75, 1e-6);
// contain 时竖图的高度用满容器（300），所以纵向没有留白；横向才是留白的那一侧
check("竖图 contain：纵向无留白，top = 0.3 × 300", letterboxed.top, 90, 1e-6);

// 场景六：边界与异常
check("尺寸为 0 时返回 null", drawRectFor("cover", 0, 300, 900, 1200), null);
check("bbox 缺失返回 null", markRectFor(null, coverRect), null);
check("bbox 退化成一个点返回 null", markRectFor([0.5, 0.5, 0.5, 0.5], coverRect), null);
check("bbox 越界会被夹回容器", markRectFor([-1, -1, 2, 2], coverRect), {
  left: 0,
  top: 0,
  width: 400,
  height: 300,
});

if (failed > 0) {
  console.log(`\n[失败] ${failed} 项未通过`);
  process.exit(1);
}
console.log("\n[通过] 网页标注框坐标换算全部通过");
