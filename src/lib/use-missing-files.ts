"use client";

import { useEffect, useState } from "react";

/**
 * 问后端"这些材料文件在不在"，返回不存在的路径集合。
 *
 * 预置的规则样例案件只有文件名、没有真实照片；早期上传的案件也可能已被清理。
 * 提前知道哪些文件没有，就不会先渲染一层黑框、再等加载失败。
 */
export function useMissingFiles(paths: string[]): Set<string> {
  const [missing, setMissing] = useState<Set<string>>(new Set());
  const key = paths.join("\u0000");

  useEffect(() => {
    // 没有文件就不必请求；保持上一次的结果即可（此时界面上也没有图片需要判断）
    if (paths.length === 0) return;
    let cancelled = false;
    fetch("/api/case-file/exists", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paths }),
    })
      .then(async (response) => {
        if (!response.ok) {
          // 没有后端（例如纯静态演示版）时，材料原图本来就取不到
          return { exists: Object.fromEntries(paths.map((item) => [item, false])) };
        }
        return (await response.json()) as { exists?: Record<string, boolean> };
      })
      .then((data) => {
        if (cancelled || !data?.exists) return;
        const next = new Set<string>();
        for (const [item, ok] of Object.entries(data.exists)) {
          if (!ok) next.add(item);
        }
        setMissing(next);
      })
      .catch(() => {
        // 请求失败不阻塞展示：仍按"文件存在"渲染，加载失败时再退化为占位
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  return missing;
}
