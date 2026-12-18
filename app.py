import base64
import re
import time
from collections import defaultdict, deque
import requests
from flask import Flask, render_template_string, request, jsonify

app = Flask(__name__)

# بيانات حساب Cloudflare
ACCOUNT_ID = "c7fe0cd5cf1cc4f1e67a7718539cbe8c"
API_TOKEN = "cfut_k3N2CBkZpsFkcQgSxkJSZ46d0hD0rjMcNLea03TU99c07f39"

IMAGE_MODEL = "@cf/black-forest-labs/flux-1-schnell"
CHAT_MODELS = [
    "@cf/deepseek-ai/deepseek-v4.1-flash-1017",
    "@cf/meta/llama-3.1-8b-instruct",
]

APP_NAME = "Hoppy"
COMPANY_NAME = "Kether"
IMAGE_LIMIT = 2
REFUSAL_MESSAGE = "اعتذر لايمكنني توليد هذا نمط"

BLOCKED_PATTERNS = [
    r"\b(nsfw|porn|porno|pornography|xxx|hentai|erotic|explicit|nude|nudes|naked|topless|sex|sexual|orgasm|fetish|bdsm|incest|bestiality|zoophilia|rape|molest|gore|snuff)\b",
    r"\b(teen\s*nude|underage|child\s*(sex|porn|nude)|csam)\b",
    r"(اباحي|إباحي|بورنو|عاري|عارية|تعري|سكس|جنس|ممارسة\s*الجنس|قذف|شهوة|هنتاي|اغتصاب|تحرش|شذوذ|لواط|سحاق|دماء\s*وحشية|تقطيع\s*جثث)",
]

RATE_LIMIT_MAX = 120
RATE_LIMIT_WINDOW_SEC = 3600
ip_requests = defaultdict(deque)
image_usage_by_ip = defaultdict(int)


def get_client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return (request.remote_addr or "unknown").strip()


def is_rate_limited(ip_addr: str) -> bool:
    now = time.time()
    q = ip_requests[ip_addr]
    while q and (now - q[0]) > RATE_LIMIT_WINDOW_SEC:
        q.popleft()
    if len(q) >= RATE_LIMIT_MAX:
        return True
    q.append(now)
    return False


def is_inappropriate_prompt(text: str) -> bool:
    cleaned = (text or "").lower().strip()
    for pattern in BLOCKED_PATTERNS:
        if re.search(pattern, cleaned, flags=re.IGNORECASE):
            return True
    return False


def extract_base64_image(response: requests.Response):
    content_type = (response.headers.get("Content-Type") or "").lower()
    if "application/json" in content_type:
        data = response.json()
        if isinstance(data, dict):
            result = data.get("result")
            if isinstance(result, dict) and result.get("image"):
                return result["image"]
            if data.get("image"):
                return data["image"]
        return None
    if response.content:
        return base64.b64encode(response.content).decode("utf-8")
    return None


def extract_chat_reply(data: dict) -> str:
    if not isinstance(data, dict):
        return ""
    res = data.get("result")
    if isinstance(res, dict):
        for key in ("response", "reply", "text", "content", "output_text"):
            val = res.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        choices = res.get("choices")
        if isinstance(choices, list) and choices:
            msg = choices[0].get("message") or {}
            if isinstance(msg.get("content"), str) and msg["content"].strip():
                return msg["content"].strip()
    if isinstance(res, str) and res.strip():
        return res.strip()
    return ""


HTML_PAGE = """
<!DOCTYPE html>
<html lang="ar" dir="rtl" data-theme="blue">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Hoppy — Kether</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Arabic:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
        :root {
            --bg-main: #060d1f;
            --bg-side: #071126;
            --bg-card: rgba(15, 27, 56, 0.74);
            --bg-cmd: rgba(12, 23, 49, 0.92);
            --bg-stream: rgba(7, 15, 34, 0.72);
            --border-soft: rgba(148, 163, 184, 0.18);
            --text-main: #f8fafc;
            --text-muted: #94a3b8;
            --accent: #2563eb;
            --accent-glow: rgba(59, 130, 246, 0.55);
            --orb-1: #93c5fd;
            --orb-2: #3b82f6;
            --orb-3: #1d4ed8;
            --orb-4: #09132b;
            --glow-radial: radial-gradient(circle at 50% 24%, rgba(37, 99, 235, 0.36) 0%, rgba(11, 24, 56, 0.52) 40%, #060d1f 76%);
        }

        html[data-theme="dark"] {
            --bg-main: #090b10;
            --bg-side: #0d1017;
            --bg-card: rgba(20, 24, 34, 0.82);
            --bg-cmd: rgba(16, 20, 29, 0.95);
            --bg-stream: rgba(11, 14, 21, 0.78);
            --border-soft: rgba(148, 163, 184, 0.14);
            --text-main: #f3f4f6;
            --text-muted: #9ca3af;
            --accent: #3b82f6;
            --accent-glow: rgba(56, 189, 248, 0.45);
            --orb-1: #bae6fd;
            --orb-2: #38bdf8;
            --orb-3: #1d4ed8;
            --orb-4: #090b10;
            --glow-radial: radial-gradient(circle at 50% 24%, rgba(56, 189, 248, 0.16) 0%, rgba(15, 23, 42, 0.35) 45%, #090b10 78%);
        }

        html[data-theme="light"] {
            --bg-main: #f1f5f9;
            --bg-side: #e2e8f0;
            --bg-card: rgba(255, 255, 255, 0.9);
            --bg-cmd: rgba(255, 255, 255, 0.96);
            --bg-stream: rgba(255, 255, 255, 0.85);
            --border-soft: rgba(15, 23, 42, 0.14);
            --text-main: #0f172a;
            --text-muted: #475569;
            --accent: #2563eb;
            --accent-glow: rgba(37, 99, 235, 0.35);
            --orb-1: #dbeafe;
            --orb-2: #3b82f6;
            --orb-3: #1d4ed8;
            --orb-4: #1e3a8a;
            --glow-radial: radial-gradient(circle at 50% 24%, rgba(59, 130, 246, 0.18) 0%, rgba(219, 234, 254, 0.45) 48%, #f1f5f9 80%);
        }

        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
            font-family: 'IBM Plex Sans Arabic', system-ui, -apple-system, 'Segoe UI', Tahoma, sans-serif;
        }

        body {
            background: var(--bg-main);
            color: var(--text-main);
            min-height: 100dvh;
            display: flex;
            overflow-x: hidden;
            transition: background 0.25s ease, color 0.25s ease;
        }

        .splash-screen {
            position: fixed;
            inset: 0;
            z-index: 200;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: clamp(16px, 4vw, 32px);
            background: #040814;
            overflow: hidden;
            transition: opacity 0.35s ease, visibility 0.35s ease;
        }

        .splash-screen.hidden {
            opacity: 0;
            visibility: hidden;
            pointer-events: none;
        }

        .splash-bg {
            position: absolute;
            inset: -25%;
            background:
                radial-gradient(circle at 22% 28%, rgba(37, 99, 235, 0.46), transparent 45%),
                radial-gradient(circle at 78% 72%, rgba(14, 165, 233, 0.32), transparent 48%),
                radial-gradient(circle at 50% 50%, rgba(15, 23, 42, 0.9), #03060f 75%);
            filter: blur(22px);
            animation: bgShift 9s ease-in-out infinite alternate;
        }

        @keyframes bgShift {
            0% { transform: translate(-2%, -2%) scale(1) rotate(0deg); }
            50% { transform: translate(2.5%, -1.5%) scale(1.06) rotate(4deg); }
            100% { transform: translate(-1.5%, 2.5%) scale(1.03) rotate(-3deg); }
        }

        .splash-card {
            position: relative;
            z-index: 2;
            width: min(540px, 94vw);
            background: rgba(8, 15, 34, 0.78);
            border: 1px solid rgba(96, 165, 250, 0.28);
            border-radius: 26px;
            padding: clamp(24px, 5vw, 44px) clamp(18px, 4vw, 36px);
            text-align: center;
            backdrop-filter: blur(16px);
            box-shadow: 0 24px 70px rgba(0, 0, 0, 0.65), 0 0 40px rgba(37, 99, 235, 0.22);
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: 16px;
        }

        .splash-badge {
            display: inline-flex;
            align-items: center;
            gap: 8px;
            padding: 5px 14px;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 600;
            color: #93c5fd;
            background: rgba(37, 99, 235, 0.16);
            border: 1px solid rgba(96, 165, 250, 0.32);
        }

        .splash-company {
            font-size: clamp(2.1rem, 6vw, 3.1rem);
            font-weight: 700;
            letter-spacing: 0.04em;
            background: linear-gradient(135deg, #ffffff 0%, #93c5fd 55%, #38bdf8 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            line-height: 1.15;
        }

        .splash-desc {
            font-size: clamp(0.95rem, 2.2vw, 1.1rem);
            color: #cbd5e1;
            max-width: 420px;
            line-height: 1.7;
        }

        .splash-actions {
            width: 100%;
            display: flex;
            flex-direction: column;
            gap: 10px;
            margin-top: 6px;
        }

        .enter-btn {
            width: 100%;
            padding: 14px 22px;
            border-radius: 15px;
            border: 1px solid rgba(147, 197, 253, 0.45);
            background: linear-gradient(135deg, #1d4ed8 0%, #2563eb 55%, #0284c7 100%);
            color: #ffffff;
            font-size: clamp(0.98rem, 2vw, 1.08rem);
            font-weight: 700;
            cursor: pointer;
            box-shadow: 0 10px 30px rgba(37, 99, 235, 0.45);
            transition: transform 0.18s ease, box-shadow 0.18s ease;
        }

        .enter-btn:hover {
            transform: translateY(-2px);
            box-shadow: 0 14px 36px rgba(59, 130, 246, 0.62);
        }

        .lang-switch-btn {
            align-self: center;
            padding: 9px 18px;
            border-radius: 999px;
            border: 1px solid rgba(148, 163, 184, 0.28);
            background: rgba(15, 23, 42, 0.72);
            color: #e2e8f0;
            font-size: 0.88rem;
            font-weight: 600;
            cursor: pointer;
        }

        .sidebar {
            width: clamp(200px, 20vw, 240px);
            background: var(--bg-side);
            border-inline-end: 1px solid var(--border-soft);
            display: flex;
            flex-direction: column;
            padding: 14px 10px;
            gap: 10px;
            flex-shrink: 0;
        }

        .side-top {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 4px 6px;
        }

        .side-brand {
            font-weight: 700;
            font-size: 0.98rem;
            color: var(--text-main);
        }

        .icon-btn {
            width: 34px;
            height: 34px;
            border-radius: 9px;
            border: 1px solid var(--border-soft);
            background: var(--bg-card);
            color: var(--text-main);
            cursor: pointer;
            font-size: 0.92rem;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
        }

        .icon-btn:hover {
            border-color: var(--accent);
        }

        .history-list {
            flex: 1;
            overflow-y: auto;
            display: flex;
            flex-direction: column;
            gap: 6px;
        }

        .history-item {
            padding: 8px 10px;
            border-radius: 10px;
            background: var(--bg-card);
            border: 1px solid transparent;
            color: var(--text-muted);
            font-size: 0.8rem;
            cursor: pointer;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            text-align: start;
        }

        .history-item:hover, .history-item.active {
            border-color: var(--accent);
            color: var(--text-main);
        }

        .side-foot {
            border-top: 1px solid var(--border-soft);
            padding-top: 10px;
            display: flex;
            flex-direction: column;
            gap: 6px;
            font-size: 0.78rem;
            color: var(--text-muted);
        }

        .quota-line {
            display: flex;
            justify-content: space-between;
            font-weight: 600;
            color: var(--text-main);
        }

        .mini-reset {
            background: transparent;
            border: none;
            color: var(--text-muted);
            font-size: 0.74rem;
            cursor: pointer;
            text-align: start;
            text-decoration: underline;
        }

        .main-wrap {
            flex: 1;
            min-width: 0;
            min-height: 100dvh;
            display: flex;
            flex-direction: column;
            background: var(--glow-radial);
        }

        .topbar {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: clamp(10px, 2vw, 14px) clamp(12px, 3vw, 22px);
            gap: 10px;
            flex-wrap: wrap;
        }

        .mobile-menu-btn {
            display: none;
        }

        .mode-switch {
            display: inline-flex;
            background: var(--bg-cmd);
            border: 1px solid var(--border-soft);
            border-radius: 999px;
            padding: 3px;
            gap: 4px;
        }

        .mode-pill {
            padding: 6px 14px;
            border-radius: 999px;
            border: none;
            background: transparent;
            color: var(--text-muted);
            font-size: clamp(0.8rem, 1.5vw, 0.86rem);
            font-weight: 600;
            cursor: pointer;
        }

        .mode-pill.active {
            background: var(--accent);
            color: #ffffff;
        }

        .settings-btn {
            padding: 7px 14px;
            border-radius: 999px;
            background: var(--bg-cmd);
            border: 1px solid var(--border-soft);
            color: var(--text-main);
            font-size: clamp(0.8rem, 1.5vw, 0.86rem);
            font-weight: 600;
            cursor: pointer;
        }

        .center-stage {
            flex: 1;
            width: 100%;
            max-width: min(840px, 95vw);
            margin: 0 auto;
            padding: 8px clamp(10px, 2.5vw, 20px) clamp(14px, 2.5vw, 20px);
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            gap: clamp(10px, 2vw, 16px);
        }

        .hero-box {
            text-align: center;
            padding: clamp(8px, 2vh, 16px) 8px 6px;
        }

        .dance-orb-wrap {
            position: relative;
            width: clamp(78px, 12vw, 100px);
            height: clamp(78px, 12vw, 100px);
            margin: 0 auto 14px;
            display: flex;
            align-items: center;
            justify-content: center;
        }

        .orb-ring {
            position: absolute;
            inset: 4px;
            border-radius: 50%;
            border: 2px dashed rgba(96, 165, 250, 0.45);
            animation: ringSpin 7s linear infinite;
        }

        .dance-orb {
            position: relative;
            width: 76%;
            height: 76%;
            border-radius: 50%;
            background: radial-gradient(circle at 30% 28%, var(--orb-1) 0%, var(--orb-2) 38%, var(--orb-3) 72%, var(--orb-4) 100%);
            box-shadow: 0 0 36px var(--accent-glow);
            animation: danceMove 3.2s ease-in-out infinite;
        }

        @keyframes danceMove {
            0% { transform: translate(0px, 0px) scale(1) rotate(0deg); border-radius: 50%; }
            25% { transform: translate(8px, -9px) scale(1.05, 0.96) rotate(8deg); border-radius: 47% 53% 51% 49%; }
            50% { transform: translate(0px, -4px) scale(0.97, 1.05) rotate(0deg); border-radius: 52% 48% 47% 53%; }
            75% { transform: translate(-8px, -9px) scale(1.04, 0.97) rotate(-8deg); border-radius: 49% 51% 53% 47%; }
            100% { transform: translate(0px, 0px) scale(1) rotate(0deg); border-radius: 50%; }
        }

        @keyframes ringSpin {
            from { transform: rotate(0deg) scale(0.96); }
            50% { transform: rotate(180deg) scale(1.05); }
            to { transform: rotate(360deg) scale(0.96); }
        }

        .hero-title {
            font-size: clamp(1.15rem, 2.5vw, 1.55rem);
            font-weight: 700;
            line-height: 1.45;
        }

        .agents-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
            gap: clamp(8px, 1.5vw, 12px);
        }

        .agent-card {
            background: var(--bg-card);
            border: 1px solid var(--border-soft);
            border-radius: 14px;
            padding: 13px 14px;
            display: flex;
            align-items: flex-start;
            gap: 12px;
            cursor: pointer;
            text-align: start;
        }

        .agent-card:hover {
            border-color: var(--accent);
        }

        .agent-ico {
            width: 34px;
            height: 34px;
            border-radius: 10px;
            background: rgba(37, 99, 235, 0.18);
            color: #60a5fa;
            display: flex;
            align-items: center;
            justify-content: center;
            font-weight: 700;
            flex-shrink: 0;
        }

        .agent-name { font-size: 0.9rem; font-weight: 700; margin-bottom: 3px; }
        .agent-desc { font-size: 0.78rem; color: var(--text-muted); }

        .stream-box {
            flex: 1;
            min-height: 220px;
            max-height: min(58dvh, 440px);
            overflow-y: auto;
            display: none;
            flex-direction: column;
            gap: 10px;
            padding: 12px;
            border-radius: 16px;
            background: var(--bg-stream);
            border: 1px solid var(--border-soft);
        }

        .stream-box.has-items { display: flex; }

        .msg {
            max-width: min(88%, 640px);
            padding: 10px 14px;
            border-radius: 14px;
            font-size: clamp(0.88rem, 1.4vw, 0.95rem);
            line-height: 1.65;
            white-space: pre-wrap;
            word-wrap: break-word;
        }

        .msg.user { align-self: flex-start; background: var(--accent); color: #ffffff; }
        .msg.bot { align-self: flex-end; background: var(--bg-card); border: 1px solid var(--border-soft); }

        .msg-actions {
            margin-top: 6px;
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            justify-content: flex-end;
        }

        .copy-btn, .view-btn {
            background: rgba(37, 99, 235, 0.16);
            border: 1px solid var(--border-soft);
            color: var(--text-main);
            font-size: 0.74rem;
            font-weight: 600;
            padding: 3px 9px;
            border-radius: 7px;
            cursor: pointer;
        }

        .msg-img {
            max-width: 100%;
            max-height: min(38dvh, 300px);
            border-radius: 12px;
            display: block;
            margin-top: 6px;
            cursor: pointer;
        }

        .dl-chip {
            display: inline-block;
            padding: 3px 10px;
            border-radius: 7px;
            background: #16a34a;
            color: #ffffff;
            text-decoration: none;
            font-size: 0.74rem;
            font-weight: 600;
        }

        .typing-wave { display: inline-flex; align-items: center; gap: 5px; height: 20px; }
        .typing-wave i {
            display: block; width: 7px; height: 7px; border-radius: 50%; background: #38bdf8;
            animation: upDown 0.85s infinite ease-in-out;
        }
        .typing-wave i:nth-child(2) { animation-delay: 0.15s; }
        .typing-wave i:nth-child(3) { animation-delay: 0.3s; }

        @keyframes upDown {
            0%, 100% { transform: translateY(4px); opacity: 0.45; }
            50% { transform: translateY(-5px); opacity: 1; }
        }

        .dock-wrap { display: flex; flex-direction: column; gap: 6px; }

        .emoji-bar {
            display: flex;
            gap: 6px;
            overflow-x: auto;
            padding: 2px;
        }

        .emoji-btn {
            border: 1px solid var(--border-soft);
            background: var(--bg-card);
            border-radius: 8px;
            padding: 4px 8px;
            font-size: 1rem;
            cursor: pointer;
            flex-shrink: 0;
        }

        .cmd-box {
            background: var(--bg-cmd);
            border: 1px solid var(--border-soft);
            border-radius: 16px;
            padding: 10px 12px;
            display: flex;
            align-items: center;
            gap: 8px;
        }

        .cmd-box:focus-within { border-color: var(--accent); }

        .cmd-input {
            flex: 1; min-width: 0; background: transparent; border: none;
            color: var(--text-main); font-size: clamp(0.9rem, 1.5vw, 0.98rem); outline: none;
        }

        .go-btn {
            width: 38px; height: 38px; border-radius: 10px; border: none;
            background: var(--accent); color: #ffffff; font-weight: 700; cursor: pointer; flex-shrink: 0;
        }

        .modal-backdrop {
            position: fixed; inset: 0; background: rgba(0, 0, 0, 0.72);
            display: none; align-items: center; justify-content: center; padding: 16px; z-index: 300;
        }
        .modal-backdrop.open { display: flex; }

        .modal-card {
            width: 100%; max-width: 360px; background: var(--bg-side);
            border: 1px solid var(--border-soft); border-radius: 18px; padding: 18px;
            display: flex; flex-direction: column; gap: 14px;
        }

        .lightbox-card {
            width: min(760px, 95vw); max-height: 92dvh; background: var(--bg-side);
            border: 1px solid var(--border-soft); border-radius: 20px; padding: 16px;
            display: flex; flex-direction: column; gap: 12px;
        }

        .lightbox-img {
            width: 100%; max-height: 68dvh; object-fit: contain;
            border-radius: 14px; background: rgba(0, 0, 0, 0.35);
        }

        .modal-head { display: flex; justify-content: space-between; align-items: center; font-weight: 700; }
        .setting-group { display: flex; flex-direction: column; gap: 6px; }
        .setting-label { font-size: 0.84rem; color: var(--text-muted); font-weight: 600; }
        .setting-select {
            width: 100%; padding: 10px 12px; border-radius: 12px;
            border: 1px solid var(--border-soft); background: var(--bg-main); color: var(--text-main);
        }

        @media (max-width: 768px) {
            .sidebar {
                position: fixed; top: 0; bottom: 0; inset-inline-start: -245px;
                z-index: 60; transition: inset-inline-start 0.22s ease;
            }
            .sidebar.open { inset-inline-start: 0; }
            .mobile-menu-btn { display: inline-flex; }
            .msg { max-width: 92%; }
        }
    </style>
</head>
<body>
    <section class="splash-screen" id="splashScreen">
        <div class="splash-bg"></div>
        <div class="splash-card">
            <span class="splash-badge" id="splashBadge">ذكاء اصطناعي مفتوح المصدر</span>
            <h1 class="splash-company">{{ company_name }}</h1>
            <p class="splash-desc" id="splashDesc">
                شركة ذكاء اصطناعي مفتوحة المصدر تقدم أدوات ذكية وسريعة للمحادثة والكتابة وتوليد الصور.
            </p>
            <div class="splash-actions">
                <button type="button" class="enter-btn" id="btnStartHoppy" onclick="enterApp()">ابدأ الدردشة مع هوبي</button>
                <button type="button" class="lang-switch-btn" id="btnSplashLang" onclick="toggleSplashLang()">English</button>
            </div>
        </div>
    </section>

    <aside class="sidebar" id="sidebar">
        <div class="side-top">
            <span class="side-brand">Hoppy</span>
            <button type="button" class="icon-btn" onclick="newChat()" title="New">+</button>
        </div>
        <div class="history-list" id="historyList"></div>
        <div class="side-foot">
            <div class="quota-line">
                <span id="lblImagesLeft">الصور المتبقية</span>
                <span id="quotaText">2 / 2</span>
            </div>
            <button type="button" class="mini-reset" id="btnResetQuota" onclick="resetQuota()">إعادة ضبط (2)</button>
        </div>
    </aside>

    <div class="main-wrap">
        <div class="topbar">
            <div style="display:flex;align-items:center;gap:8px;">
                <button type="button" class="icon-btn mobile-menu-btn" onclick="toggleSidebar()">☰</button>
                <div class="mode-switch">
                    <button type="button" class="mode-pill active" id="pillChat" onclick="setMode('chat')">محادثة</button>
                    <button type="button" class="mode-pill" id="pillImg" onclick="setMode('image')">توليد صور</button>
                </div>
            </div>
            <button type="button" class="settings-btn" id="btnSettings" onclick="openSettings()">⚙ الإعدادات</button>
        </div>

        <div class="center-stage">
            <div class="hero-box" id="heroBox">
                <div class="dance-orb-wrap">
                    <div class="orb-ring"></div>
                    <div class="dance-orb"></div>
                </div>
                <h1 class="hero-title" id="heroTitle">أنا مساعدك الذكي Hoppy، كيف أساعدك اليوم؟</h1>
            </div>

            <div class="stream-box" id="streamBox"></div>

            <div class="agents-grid" id="agentsGrid">
                <button type="button" class="agent-card" onclick="useCard('chat', 'c1')">
                    <span class="agent-ico">▶</span>
                    <div>
                        <div class="agent-name" id="c1Title">كاتب المحتوى</div>
                        <div class="agent-desc" id="c1Desc">أفكار وسكريبتات مرتبة وسريعة.</div>
                    </div>
                </button>
                <button type="button" class="agent-card" onclick="useCard('chat', 'c2')">
                    <span class="agent-ico">✉</span>
                    <div>
                        <div class="agent-name" id="c2Title">صياغة الرسائل</div>
                        <div class="agent-desc" id="c2Desc">رسائل واضحة ومرتبة لأي غرض.</div>
                    </div>
                </button>
                <button type="button" class="agent-card" onclick="useCard('chat', 'c3')">
                    <span class="agent-ico">◎</span>
                    <div>
                        <div class="agent-name" id="c3Title">تحليل وتلخيص</div>
                        <div class="agent-desc" id="c3Desc">تلخيص النقاط والأفكار بوضوح.</div>
                    </div>
                </button>
                <button type="button" class="agent-card" onclick="useCard('image', 'c4')">
                    <span class="agent-ico">✦</span>
                    <div>
                        <div class="agent-name" id="c4Title">توليد الصور</div>
                        <div class="agent-desc" id="c4Desc">إنشاء صور عالية الجودة بوضوح.</div>
                    </div>
                </button>
            </div>

            <div class="dock-wrap">
                <div class="emoji-bar">
                    <button type="button" class="emoji-btn" onclick="insertEmoji('😊')">😊</button>
                    <button type="button" class="emoji-btn" onclick="insertEmoji('😂')">😂</button>
                    <button type="button" class="emoji-btn" onclick="insertEmoji('🔥')">🔥</button>
                    <button type="button" class="emoji-btn" onclick="insertEmoji('💡')">💡</button>
                    <button type="button" class="emoji-btn" onclick="insertEmoji('👍')">👍</button>
                    <button type="button" class="emoji-btn" onclick="insertEmoji('❤️')">❤️</button>
                    <button type="button" class="emoji-btn" onclick="insertEmoji('🤔')">🤔</button>
                    <button type="button" class="emoji-btn" onclick="insertEmoji('✨')">✨</button>
                    <button type="button" class="emoji-btn" onclick="insertEmoji('🚀')">🚀</button>
                </div>

                <div class="cmd-box">
                    <input type="text" class="cmd-input" id="cmdInput" placeholder="اكتب رسالتك هنا..." onkeydown="if(event.key==='Enter') runSubmit()">
                    <button type="button" class="go-btn" id="goBtn" onclick="runSubmit()">➤</button>
                </div>
            </div>
        </div>
    </div>

    <!-- نافذة عرض الصورة -->
    <div class="modal-backdrop" id="lightboxModal" onclick="if(event.target===this) closeLightbox()">
        <div class="lightbox-card">
            <div class="modal-head">
                <span id="lightboxTitle">عرض الصورة</span>
                <button type="button" class="icon-btn" onclick="closeLightbox()">✕</button>
            </div>
            <img class="lightbox-img" id="lightboxImg" alt="generated">
            <div style="display:flex;justify-content:flex-end;">
                <a class="dl-chip" id="lightboxDownload" download="hoppy-image.jpg">تحميل الصورة</a>
            </div>
        </div>
    </div>

    <!-- الإعدادات -->
    <div class="modal-backdrop" id="settingsModal" onclick="if(event.target===this) closeSettings()">
        <div class="modal-card">
            <div class="modal-head">
                <span id="settingsTitle">الإعدادات</span>
                <button type="button" class="icon-btn" onclick="closeSettings()">✕</button>
            </div>
            <div class="setting-group">
                <label class="setting-label" for="langSelect" id="lblLang">اللغة</label>
                <select class="setting-select" id="langSelect" onchange="applyLang(this.value)">
                    <option value="ar">العربية</option>
                    <option value="en">English</option>
                </select>
            </div>
            <div class="setting-group">
                <label class="setting-label" for="themeSelect" id="lblTheme">الوضع</label>
                <select class="setting-select" id="themeSelect" onchange="applyTheme(this.value)">
                    <option value="blue" id="optBlue">أزرق عميق</option>
                    <option value="dark" id="optDark">داكن</option>
                    <option value="light" id="optLight">فاتح</option>
                </select>
            </div>
        </div>
    </div>

    <script>
        const MAX_IMAGES = {{ image_limit }};
        let remainingImages = {{ remaining_images }};
        let currentMode = "chat";
        let currentLang = localStorage.getItem("hoppy_lang") || "ar";
        let currentTheme = localStorage.getItem("hoppy_theme") || "blue";
        let sessions = JSON.parse(localStorage.getItem("hoppy_sessions_v2") || "[]");
        let activeSessionId = null;

        const I18N = {
            ar: {
                dir: "rtl", splashBadge: "ذكاء اصطناعي مفتوح المصدر",
                splashDesc: "شركة ذكاء اصطناعي مفتوحة المصدر تقدم أدوات ذكية وسريعة للمحادثة والكتابة وتوليد الصور.",
                btnStartHoppy: "ابدأ الدردشة مع هوبي", btnSplashLang: "English",
                pillChat: "محادثة", pillImg: "توليد صور", btnSettings: "⚙ الإعدادات",
                heroTitle: "أنا مساعدك الذكي Hoppy، كيف أساعدك اليوم؟",
                c1Title: "كاتب المحتوى", c1Desc: "أفكار وسكريبتات مرتبة وسريعة.", c1Prompt: "اكتب لي فكرة وسكريبت جذاب لمحتوى قصير ومرتب.",
                c2Title: "صياغة الرسائل", c2Desc: "رسائل واضحة ومرتبة لأي غرض.", c2Prompt: "اكتب لي رسالة واضحة ومختصرة بلغة مرتبة.",
                c3Title: "تحليل وتلخيص", c3Desc: "تلخيص النقاط والأفكار بوضوح.", c3Prompt: "لخص لي هذا الموضوع بنقاط واضحة ومرتبة.",
                c4Title: "توليد الصور", c4Desc: "إنشاء صور عالية الجودة بوضوح.", c4Prompt: "تصميم حديث وبسيط بخلفية زرقاء داكنة وإضاءة ناعمة",
                phChat: "اكتب رسالتك هنا...", phImg: "اكتب وصف الصورة هنا...",
                lblImagesLeft: "الصور المتبقية", btnResetQuota: "إعادة ضبط (2)",
                newChatTitle: "محادثة جديدة", copy: "نسخ", copied: "تم النسخ",
                viewModal: "عرض في نافذة", lightboxTitle: "عرض الصورة", download: "تحميل الصورة",
                limitReached: "لقد وصلت إلى الحد المسموح لتوليد الصور (2).",
                settingsTitle: "الإعدادات", lblLang: "اللغة", lblTheme: "الوضع",
                optBlue: "أزرق عميق", optDark: "داكن", optLight: "فاتح"
            },
            en: {
                dir: "ltr", splashBadge: "Open Source AI",
                splashDesc: "An open-source AI company delivering fast, smart tools for chat, writing, and image generation.",
                btnStartHoppy: "Start Chatting with Hoppy", btnSplashLang: "العربية",
                pillChat: "Chat", pillImg: "Image Gen", btnSettings: "⚙ Settings",
                heroTitle: "I'm Your AI Assistant Hoppy, How Can I Assist You Today?",
                c1Title: "Content Writer", c1Desc: "Clean, fast ideas and short scripts.", c1Prompt: "Write a clean and engaging idea and short script.",
                c2Title: "Message Drafting", c2Desc: "Clear, structured messages for any need.", c2Prompt: "Draft a clear and concise message in clean language.",
                c3Title: "Analyze & Summarize", c3Desc: "Summarize key points with clarity.", c3Prompt: "Summarize this topic into clear bullet points.",
                c4Title: "Image Generation", c4Desc: "Create clean, high-quality visuals.", c4Prompt: "Modern minimal design on a deep blue background with soft light",
                phChat: "Type your message here...", phImg: "Describe the image you want to generate...",
                lblImagesLeft: "Images Left", btnResetQuota: "Reset Limit (2)",
                newChatTitle: "New Chat", copy: "Copy", copied: "Copied",
                viewModal: "View in Modal", lightboxTitle: "Image Preview", download: "Download Image",
                limitReached: "You have reached the image generation limit (2).",
                settingsTitle: "Settings", lblLang: "Language", lblTheme: "Theme",
                optBlue: "Deep Blue", optDark: "Dark", optLight: "Light"
            }
        };

        function enterApp() { document.getElementById("splashScreen").classList.add("hidden"); }
        function toggleSplashLang() { applyLang(currentLang === "ar" ? "en" : "ar"); }
        function applyTheme(theme) {
            currentTheme = theme;
            document.documentElement.setAttribute("data-theme", theme);
            document.getElementById("themeSelect").value = theme;
            localStorage.setItem("hoppy_theme", theme);
        }

        function applyLang(lang) {
            currentLang = lang;
            const t = I18N[lang] || I18N.ar;
            document.documentElement.lang = lang;
            document.documentElement.dir = t.dir;
            document.getElementById("langSelect").value = lang;
            localStorage.setItem("hoppy_lang", lang);

            ["splashBadge","splashDesc","btnStartHoppy","btnSplashLang","pillChat","pillImg","btnSettings",
             "heroTitle","c1Title","c1Desc","c2Title","c2Desc","c3Title","c3Desc","c4Title","c4Desc",
             "lblImagesLeft","btnResetQuota","lightboxTitle","download","settingsTitle","lblLang","lblTheme",
             "optBlue","optDark","optLight"].forEach(id => {
                const el = document.getElementById(id);
                if (el && t[id]) el.textContent = t[id];
            });
            setMode(currentMode);
            renderStream();
        }

        function openSettings() { document.getElementById("settingsModal").classList.add("open"); }
        function closeSettings() { document.getElementById("settingsModal").classList.remove("open"); }

        function openLightbox(src) {
            document.getElementById("lightboxImg").src = src;
            document.getElementById("lightboxDownload").href = src;
            document.getElementById("lightboxModal").classList.add("open");
        }
        function closeLightbox() { document.getElementById("lightboxModal").classList.remove("open"); }

        function insertEmoji(emoji) {
            const inp = document.getElementById("cmdInput");
            const start = inp.selectionStart ?? inp.value.length;
            const end = inp.selectionEnd ?? inp.value.length;
            inp.value = inp.value.slice(0, start) + emoji + inp.value.slice(end);
            inp.focus();
            inp.setSelectionRange(start + emoji.length, start + emoji.length);
        }

        function saveSessions() {
            localStorage.setItem("hoppy_sessions_v2", JSON.stringify(sessions.slice(0, 15)));
            renderHistory();
        }

        function createSession(title = "") {
            const t = I18N[currentLang] || I18N.ar;
            const id = String(Date.now()) + "_" + Math.random().toString(36).slice(2, 6);
            const s = {
                id, title: title || t.newChatTitle,
                messages: [{ role: "system", content: "You are Hoppy, a fast, clean, and helpful AI assistant. Reply clearly in the user's language." }],
                uiItems: []
            };
            sessions.unshift(s);
            activeSessionId = id;
            saveSessions();
            return s;
        }

        function getActiveSession() {
            let s = sessions.find(x => x.id === activeSessionId);
            if (!s) { s = sessions[0] || createSession(); activeSessionId = s.id; }
            return s;
        }

        function renderHistory() {
            const list = document.getElementById("historyList");
            list.innerHTML = "";
            sessions.forEach(s => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "history-item" + (s.id === activeSessionId ? " active" : "");
                btn.textContent = s.title;
                btn.onclick = () => {
                    activeSessionId = s.id;
                    renderHistory();
                    renderStream();
                    document.getElementById("sidebar").classList.remove("open");
                };
                list.appendChild(btn);
            });
        }

        function renderStream() {
            const t = I18N[currentLang] || I18N.ar;
            const s = getActiveSession();
            const box = document.getElementById("streamBox");
            const hero = document.getElementById("heroBox");
            const grid = document.getElementById("agentsGrid");

            box.innerHTML = "";
            if (!s.uiItems.length) {
                box.classList.remove("has-items");
                hero.style.display = "block";
                grid.style.display = "grid";
                return;
            }
            hero.style.display = "none";
            grid.style.display = "none";
            box.classList.add("has-items");

            s.uiItems.forEach(item => {
                const div = document.createElement("div");
                div.className = "msg " + (item.role === "user" ? "user" : "bot");

                if (item.text) {
                    const span = document.createElement("span");
                    span.textContent = item.text;
                    div.appendChild(span);
                }

                if (item.image) {
                    const img = document.createElement("img");
                    img.className = "msg-img";
                    img.src = item.image;
                    img.onclick = () => openLightbox(item.image);
                    div.appendChild(img);

                    const bar = document.createElement("div");
                    bar.className = "msg-actions";

                    const viewBtn = document.createElement("button");
                    viewBtn.type = "button";
                    viewBtn.className = "view-btn";
                    viewBtn.textContent = t.viewModal;
                    viewBtn.onclick = () => openLightbox(item.image);
                    bar.appendChild(viewBtn);

                    const dl = document.createElement("a");
                    dl.className = "dl-chip";
                    dl.href = item.image;
                    dl.download = "hoppy-image.jpg";
                    dl.textContent = t.download;
                    bar.appendChild(dl);
                    div.appendChild(bar);
                } else if (item.role === "bot" && item.text) {
                    const bar = document.createElement("div");
                    bar.className = "msg-actions";
                    const copyBtn = document.createElement("button");
                    copyBtn.type = "button";
                    copyBtn.className = "copy-btn";
                    copyBtn.textContent = t.copy;
                    copyBtn.onclick = () => {
                        if (navigator.clipboard && navigator.clipboard.writeText) {
                            navigator.clipboard.writeText(item.text).catch(() => {});
                        }
                        copyBtn.textContent = t.copied;
                        setTimeout(() => { copyBtn.textContent = t.copy; }, 1300);
                    };
                    bar.appendChild(copyBtn);
                    div.appendChild(bar);
                }
                box.appendChild(div);
            });
            box.scrollTop = box.scrollHeight;
        }

        function addTypingBubble() {
            const box = document.getElementById("streamBox");
            document.getElementById("heroBox").style.display = "none";
            document.getElementById("agentsGrid").style.display = "none";
            box.classList.add("has-items");
            const div = document.createElement("div");
            div.className = "msg bot";
            div.innerHTML = '<span class="typing-wave"><i></i><i></i><i></i></span>';
            box.appendChild(div);
            box.scrollTop = box.scrollHeight;
            return div;
        }

        function newChat() { createSession(); renderStream(); document.getElementById("sidebar").classList.remove("open"); }
        function toggleSidebar() { document.getElementById("sidebar").classList.toggle("open"); }
        function setMode(mode) {
            const t = I18N[currentLang] || I18N.ar;
            currentMode = mode;
            document.getElementById("pillChat").classList.toggle("active", mode === "chat");
            document.getElementById("pillImg").classList.toggle("active", mode === "image");
            document.getElementById("cmdInput").placeholder = mode === "image" ? t.phImg : t.phChat;
        }
        function useCard(mode, key) {
            const t = I18N[currentLang] || I18N.ar;
            setMode(mode);
            const inp = document.getElementById("cmdInput");
            inp.value = t[key + "Prompt"] || "";
            inp.focus();
        }
        function refreshQuota() { document.getElementById("quotaText").textContent = `${remainingImages} / ${MAX_IMAGES}`; }

        async function runSubmit() {
            const t = I18N[currentLang] || I18N.ar;
            const inp = document.getElementById("cmdInput");
            const goBtn = document.getElementById("goBtn");
            const text = inp.value.trim();
            if (!text) return;

            const s = getActiveSession();
            if (s.title === I18N.ar.newChatTitle || s.title === I18N.en.newChatTitle) s.title = text.slice(0, 28);
            inp.value = "";

            s.uiItems.push({ role: "user", text });
            if (currentMode === "chat") s.messages.push({ role: "user", content: text });
            saveSessions();
            renderStream();

            const loaderBubble = addTypingBubble();
            goBtn.disabled = true;

            try {
                if (currentMode === "image") {
                    if (remainingImages <= 0) {
                        s.uiItems.push({ role: "bot", text: t.limitReached });
                        saveSessions();
                        return;
                    }
                    const res = await fetch("/generate", {
                        method: "POST", headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ prompt: text })
                    });
                    const data = await res.json();
                    if (typeof data.remaining_images === "number") { remainingImages = data.remaining_images; refreshQuota(); }
                    if (!res.ok || !data.image) s.uiItems.push({ role: "bot", text: data.error || "Error" });
                    else s.uiItems.push({ role: "bot", image: "data:image/jpeg;base64," + data.image });
                } else {
                    const res = await fetch("/chat", {
                        method: "POST", headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ messages: s.messages.slice(-12) })
                    });
                    const data = await res.json();
                    if (!res.ok || !data.reply) { s.messages.pop(); s.uiItems.push({ role: "bot", text: data.error || "Error" }); }
                    else { s.messages.push({ role: "assistant", content: data.reply }); s.uiItems.push({ role: "bot", text: data.reply }); }
                }
                saveSessions();
                renderStream();
            } catch (e) {
                s.uiItems.push({ role: "bot", text: "Connection error" });
                saveSessions();
                renderStream();
            } finally {
                if (loaderBubble && loaderBubble.parentNode) loaderBubble.parentNode.removeChild(loaderBubble);
                goBtn.disabled = false;
                if (window.innerWidth > 768) inp.focus();
            }
        }

        async function resetQuota() {
            try {
                const res = await fetch("/reset-image-quota", { method: "POST" });
                const data = await res.json();
                if (typeof data.remaining_images === "number") { remainingImages = data.remaining_images; refreshQuota(); }
            } catch (e) {}
        }

        if (!sessions.length) createSession();
        else activeSessionId = sessions[0].id;
        applyTheme(currentTheme);
        applyLang(currentLang);
        renderHistory();
        refreshQuota();
    </script>
</body>
</html>
"""


@app.route("/")
def home():
    ip_addr = get_client_ip()
    remaining = max(0, IMAGE_LIMIT - image_usage_by_ip[ip_addr])
    return render_template_string(HTML_PAGE, app_name=APP_NAME, company_name=COMPANY_NAME, image_limit=IMAGE_LIMIT, remaining_images=remaining)


@app.route("/chat", methods=["POST"])
def chat():
    ip_addr = get_client_ip()
    if is_rate_limited(ip_addr):
        return jsonify({"error": "تم الوصول للحد المسموح حالياً، حاول لاحقاً."}), 429

    body = request.get_json(silent=True) or {}
    msgs = body.get("messages") or []
    last_user_msg = ""
    for m in reversed(msgs):
        if isinstance(m, dict) and m.get("role") == "user":
            last_user_msg = (m.get("content") or "").strip()
            break

    if not last_user_msg:
        return jsonify({"error": "اكتب رسالتك أولاً."}), 400
    if is_inappropriate_prompt(last_user_msg):
        return jsonify({"error": REFUSAL_MESSAGE}), 400

    headers = {"Authorization": f"Bearer {API_TOKEN.strip()}", "Content-Type": "application/json"}
    for model_name in CHAT_MODELS:
        url = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID.strip()}/ai/run/{model_name}"
        try:
            resp = requests.post(url, headers=headers, json={"messages": msgs}, timeout=60)
            if resp.status_code == 200:
                reply = extract_chat_reply(resp.json())
                if reply:
                    return jsonify({"reply": reply})
        except Exception:
            continue
    return jsonify({"error": "تعذر الحصول على رد من Hoppy حالياً."}), 500


@app.route("/generate", methods=["POST"])
def generate():
    ip_addr = get_client_ip()
    if is_rate_limited(ip_addr):
        return jsonify({"error": "تم الوصول للحد المسموح حالياً، حاول لاحقاً.", "remaining_images": max(0, IMAGE_LIMIT - image_usage_by_ip[ip_addr])}), 429
    if image_usage_by_ip[ip_addr] >= IMAGE_LIMIT:
        return jsonify({"error": f"لقد وصلت إلى الحد المسموح لتوليد الصور ({IMAGE_LIMIT}).", "remaining_images": 0}), 429

    body = request.get_json(silent=True) or {}
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        return jsonify({"error": "اكتب وصف الصورة أولاً.", "remaining_images": max(0, IMAGE_LIMIT - image_usage_by_ip[ip_addr])}), 400
    if is_inappropriate_prompt(prompt):
        return jsonify({"error": REFUSAL_MESSAGE, "remaining_images": max(0, IMAGE_LIMIT - image_usage_by_ip[ip_addr])}), 400

    url = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID.strip()}/ai/run/{IMAGE_MODEL}"
    headers = {"Authorization": f"Bearer {API_TOKEN.strip()}", "Content-Type": "application/json"}
    try:
        resp = requests.post(url, headers=headers, json={"prompt": prompt}, timeout=60)
        if resp.status_code != 200:
            return jsonify({"error": f"تعذر التوليد ({resp.status_code}).", "remaining_images": max(0, IMAGE_LIMIT - image_usage_by_ip[ip_addr])}), resp.status_code
        img_b64 = extract_base64_image(resp)
        if not img_b64:
            return jsonify({"error": "لم يتم استلام صورة من الخادم.", "remaining_images": max(0, IMAGE_LIMIT - image_usage_by_ip[ip_addr])}), 500
        image_usage_by_ip[ip_addr] += 1
        return jsonify({"image": img_b64, "remaining_images": max(0, IMAGE_LIMIT - image_usage_by_ip[ip_addr])})
    except Exception:
        return jsonify({"error": "حدث خطأ أثناء الاتصال.", "remaining_images": max(0, IMAGE_LIMIT - image_usage_by_ip[ip_addr])}), 500


@app.route("/reset-image-quota", methods=["POST"])
def reset_image_quota():
    ip_addr = get_client_ip()
    image_usage_by_ip[ip_addr] = 0
    return jsonify({"remaining_images": IMAGE_LIMIT})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
