"""多模态客户端协议自测：本地起一个假网关，验证四种协议的请求拼装与响应解析。

OpenCode Zen 在同一个 base URL 下按模型族分三种接口，加上原有的 OpenAI 兼容一共四种。
这里不碰真实密钥，全部打在本机假服务器上，避免"改完不知道对错"。
"""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vision.vlm import (  # noqa: E402
    PROVIDERS,
    VisionError,
    available_providers,
    resolve_wire,
    vision_json,
)
from vision.engine import _models_signature  # noqa: E402
from vision.engine import provider_health, recognize  # noqa: E402

# 假图片：这里只需要"有字节"，客户端只负责把它 base64 编码进请求
TINY_IMAGE = b"fake-image-bytes-for-wire-test"

RECORDED: list[dict] = []


class FakeGateway(BaseHTTPRequestHandler):
    """按路径返回各家格式的假响应，并记录收到的请求体与请求头。"""

    def log_message(self, *args):  # 静音，否则测试输出全是访问日志
        pass

    def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler 的命名约定
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        RECORDED.append({"path": self.path, "body": body, "headers": dict(self.headers)})

        # 模拟"主力通道欠费"：用特定密钥打过来的请求一律回 402
        if "zen-dead" in (self.headers.get("Authorization") or ""):
            encoded = json.dumps(
                {
                    "error": {
                        "type": "server_error",
                        "message": "Upstream request failed: Insufficient account funds",
                    }
                }
            ).encode()
            self.send_response(402)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
            return

        if self.path.endswith("/chat/completions"):
            # 少数网关把 content 做成块数组，这里顺便覆盖这个分支
            reply = {"choices": [{"message": {"content": [{"text": '{"ok":"chat"}'}]}}]}
        elif self.path.endswith("/responses"):
            reply = {
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": '{"ok":"responses"}'}],
                    }
                ]
            }
        elif self.path.endswith("/messages"):
            reply = {"content": [{"type": "text", "text": '{"ok":"messages"}'}]}
        elif ":generateContent" in self.path:
            reply = {"candidates": [{"content": {"parts": [{"text": '{"ok":"google"}'}]}}]}
        else:
            self.send_error(404)
            return

        encoded = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

    failures = 0

    def check(name: str, actual, expected) -> None:
        nonlocal failures
        ok = actual == expected
        if not ok:
            failures += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {actual!r}")

    # ---- 协议选择：模型名决定用哪种接口 ----
    zen_a = PROVIDERS["zen_a"]
    check("GLM 走 chat", resolve_wire(zen_a, "glm-5.2"), "chat")
    check("Kimi 走 chat", resolve_wire(zen_a, "kimi-k2.7-code"), "chat")
    check("GPT 走 responses", resolve_wire(zen_a, "gpt-5.6-luna"), "responses")
    check("Grok 走 responses", resolve_wire(zen_a, "grok-4.5"), "responses")
    check("Claude 走 messages", resolve_wire(zen_a, "claude-sonnet-4-5"), "messages")
    check("Qwen3.6 Plus 走 messages", resolve_wire(zen_a, "qwen3.6-plus"), "messages")
    check("Gemini 走 google", resolve_wire(zen_a, "gemini-3.5-flash"), "google")
    check(
        "固定协议的提供方不受影响",
        resolve_wire(PROVIDERS["qwen"], "qwen3-vl-flash"),
        "chat",
    )

    # ---- 提供方优先级：有 Zen 密钥就别再走阿里云 / 智谱 ----
    # 注意：这几条断言的结果取决于"本机有没有装 OpenCode 桌面客户端"，
    # 而客户端是命令行通道（occ）的开关。为了在任何机器上都一致，
    # 这里显式控制 OPENCODE_CLI，并在结束时还原成原来的值。
    saved_cli = os.environ.get("OPENCODE_CLI")
    try:
        os.environ["OPENCODE_CLI"] = "disabled"
        both = {"OPENCODE_API_KEY": "k", "VLM_API_KEY": "k", "GLM_API_KEY": "k"}
        check("有 Zen 密钥时只用主力通道", available_providers(both), ["zen_a", "zen_b"])
        check(
            "没有 Zen 密钥时回落到旧通道",
            available_providers({"VLM_API_KEY": "k", "GLM_API_KEY": "k"}),
            ["qwen", "glm"],
        )
        check("完全没密钥时为空", available_providers({}), [])

        # 关掉命令行通道这个开关本身要生效（以前有个同名函数把它忽略了）
        check(
            "OPENCODE_CLI=disabled 时命令行通道不可用",
            "occ" in available_providers({}),
            False,
        )
        os.environ["OPENCODE_CLI"] = sys.executable
        check(
            "指定了客户端路径时命令行通道可用",
            "occ" in available_providers({"VLM_API_KEY": "k"}),
            True,
        )
    finally:
        if saved_cli is None:
            os.environ.pop("OPENCODE_CLI", None)
        else:
            os.environ["OPENCODE_CLI"] = saved_cli

    # ---- 换模型必须换缓存：这是真实踩过的坑 ----
    check(
        "不同模型的缓存指纹不同",
        _models_signature({"zen_a": "gemini-3.5-flash"})
        != _models_signature({"zen_a": "glm-5.2"}),
        True,
    )
    check(
        "同一组模型指纹稳定",
        _models_signature({"zen_a": "glm-5.2", "zen_b": "gemini-3.5-flash"})
        == _models_signature({"zen_b": "gemini-3.5-flash", "zen_a": "glm-5.2"}),
        True,
    )

    # ---- 端到端：打死本机假网关 ----
    server = HTTPServer(("127.0.0.1", 0), FakeGateway)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    config = {
        "OPENCODE_API_KEY": "test-key",
        "OPENCODE_BASE_URL": f"http://127.0.0.1:{port}",
        # 自测里关掉本地客户端通道，保证不依赖机器上装没装 OpenCode
        "OPENCODE_CLI": "disabled",
    }
    encoded_image = base64.b64encode(TINY_IMAGE).decode()

    with tempfile.TemporaryDirectory() as folder:
        image = Path(folder) / "shot.png"
        image.write_bytes(TINY_IMAGE)

        cases = [
            ("glm-5.2", "chat", "/chat/completions"),
            ("gpt-5.6-luna", "responses", "/responses"),
            ("claude-sonnet-4-5", "messages", "/messages"),
            ("gemini-3.5-flash", "google", "/models/gemini-3.5-flash:generateContent"),
        ]
        for model, wire, expected_path in cases:
            RECORDED.clear()
            parsed, _ = vision_json("zen_a", image, "看图说话", config=config, model=model)
            check(f"{model} 解析出结果", parsed, {"ok": wire})
            record = RECORDED[0]
            check(f"{model} 打到正确路径", record["path"], expected_path)
            body_text = json.dumps(record["body"], ensure_ascii=False)
            check(f"{model} 带上了图片", encoded_image in body_text, True)
            check(f"{model} 带上了提示词", "看图说话" in body_text, True)

        RECORDED.clear()
        vision_json("zen_a", image, "x", config=config, model="claude-sonnet-4-5")
        headers = {key.lower(): value for key, value in RECORDED[0]["headers"].items()}
        check("messages 带 x-api-key", headers.get("x-api-key"), "test-key")
        check("messages 带 anthropic-version", headers.get("anthropic-version"), "2023-06-01")
        check("messages 带 max_tokens", RECORDED[0]["body"].get("max_tokens"), 2048)

        RECORDED.clear()
        vision_json("zen_a", image, "x", config=config, model="gemini-3.5-flash")
        headers = {key.lower(): value for key, value in RECORDED[0]["headers"].items()}
        check("google 带 x-goog-api-key", headers.get("x-goog-api-key"), "test-key")
        check(
            "google 用 inline_data 传图",
            "inline_data" in json.dumps(RECORDED[0]["body"]),
            True,
        )

        RECORDED.clear()
        parsed, _ = vision_json(
            "qwen",
            image,
            "x",
            config={"VLM_API_KEY": "k", "VLM_BASE_URL": f"http://127.0.0.1:{port}"},
            model="qwen3-vl-plus",
        )
        check("原有 qwen 提供方仍走 chat 协议", parsed, {"ok": "chat"})

        # ---- 缺密钥时给明确错误，而不是崩在别处 ----
        try:
            vision_json("zen_a", image, "x", config={}, model="glm-5.2")
            check("缺密钥应报错", "没报错", "VisionError")
        except VisionError as error:
            check("缺密钥提示缺的是哪个变量", "OPENCODE_API_KEY" in str(error), True)

        # ---- 主力通道整体不可用（欠费/未开通）时自动走备用通道，且不静默 ----
        dead_config = {
            "OPENCODE_API_KEY": "zen-dead",
            "OPENCODE_BASE_URL": f"http://127.0.0.1:{port}",
            "VLM_API_KEY": "qwen-key",
            "VLM_BASE_URL": f"http://127.0.0.1:{port}",
            "GLM_API_KEY": "glm-key",
            "GLM_BASE_URL": f"http://127.0.0.1:{port}",
            "OPENCODE_CLI": "disabled",
        }
        RECORDED.clear()
        result = recognize(image, "看图", tier="balanced", use_cache=False, config=dead_config)
        check(
            "主力欠费时改用备用通道",
            sorted({sample["provider"] for sample in result.samples}),
            ["glm", "qwen"],
        )
        check("换通道这件事被记录下来", "fallback" in result.errors, True)
        check(
            "失败的通道被标记为不可用",
            set(provider_health()) >= {"zen_a", "zen_b"},
            True,
        )

        # 第二个文件不该再白试一遍主力通道（进程内记住它已经不可用）
        second = Path(folder) / "shot2.png"
        second.write_bytes(TINY_IMAGE + b"-2")
        RECORDED.clear()
        recognize(second, "看图", tier="balanced", use_cache=False, config=dead_config)
        zen_attempts = [
            item
            for item in RECORDED
            if "zen-dead" in (item["headers"].get("Authorization") or "")
        ]
        check("失败过的通道不再重复尝试", len(zen_attempts), 0)

    server.shutdown()

    print()
    if failures:
        print(f"{failures} 项未通过")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
