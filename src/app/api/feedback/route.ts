import { execFile } from "node:child_process";
import { promisify } from "node:util";

import { NextResponse } from "next/server";

export const runtime = "nodejs";

const execFileAsync = promisify(execFile);

/**
 * 记录一条人工反馈（核保人复核纠正时调用），写入 data/feedback.json 的历史。
 * 下一次材料输入由 engine/feedback.py 读取并套用其中的规则。
 */
export async function POST(request: Request) {
  let body: {
    case?: string;
    category?: string;
    note?: string;
    ai_decision?: string;
    human_decision?: string;
    risk_points?: string[];
  };
  try {
    body = (await request.json()) as {
      case?: string;
      category?: string;
      note?: string;
      ai_decision?: string;
      human_decision?: string;
      risk_points?: string[];
    };
  } catch {
    return NextResponse.json({ error: "请求格式不正确" }, { status: 400 });
  }

  const note = (body.note ?? "").trim();
  if (!note) {
    return NextResponse.json({ error: "反馈内容不能为空" }, { status: 400 });
  }

  const python = process.env.PYTHON_BIN || "python";
  try {
    const payload = JSON.stringify({
      case: body.case ?? "",
      category: body.category ?? "人工复核",
      note,
      ai_decision: body.ai_decision ?? "",
      human_decision: body.human_decision ?? "",
      risk_points: Array.isArray(body.risk_points) ? body.risk_points : [],
    });
    const { stdout } = await execFileAsync(
      python,
      [
        "-X",
        "utf8",
        "-c",
        "import json,sys; from engine.feedback import record; p=json.loads(sys.argv[1]); print(json.dumps(record(p['case'], p['category'], p['note'], p['ai_decision'], p['human_decision'], p['risk_points']), ensure_ascii=False))",
        payload,
      ],
      { cwd: process.cwd(), timeout: 30_000, windowsHide: true },
    );
    return NextResponse.json({ ok: true, entry: JSON.parse(stdout) });
  } catch (error) {
    const detail = error instanceof Error ? error.message : String(error);
    return NextResponse.json(
      { error: `反馈记录失败：${detail.slice(0, 200)}` },
      { status: 500 },
    );
  }
}
