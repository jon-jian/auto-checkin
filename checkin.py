#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CodeBuddy + Trae 每日自动签到脚本
适用于 GitHub Actions 定时运行，纯标准库实现，零第三方依赖。

环境变量:
  CODEBUDDY_TOKEN  CodeBuddy / WorkBuddy 的 accessToken（选填，与 TRAE_TOKEN 至少配一个）
  TRAE_TOKEN       Trae CN 的 Cloud-IDE-JWT token（选填）
  SC_KEY           Server 酱推送 sendkey（可选，留空则不推送）
  WEBHOOK_URL      通用 Webhook 推送地址（可选，POST JSON {content: "..."}）

Trae 设备信息（可选，一般不用改）:
  TRAE_MARKET_USER_ID / TRAE_DEVICE_ID / TRAE_SESSION_ID
"""

import os
import sys
import json
import time
import uuid
import base64
import datetime
import urllib.request
import urllib.error

# ============================================================
# 通用工具
# ============================================================

def log(msg):
    """带时间戳的日志输出"""
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}")


def post_json(url, headers, data=None, timeout=30):
    """发送 POST JSON 请求，返回 (status_code, json_body)"""
    body = json.dumps(data or {}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={**headers, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, {"raw": raw}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8") if e.fp else ""
        try:
            return e.code, json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return e.code, {"raw": raw, "error": str(e)}
    except Exception as e:
        return 0, {"error": str(e)}


def push_notification(title, content, sc_key="", webhook_url=""):
    """通过 Server 酱或通用 Webhook 推送通知"""
    text = f"{title}\n{content}"

    if sc_key:
        try:
            url = f"https://sctapi.ftqq.com/{sc_key}.send"
            data = {"title": title, "desp": content}
            body = json.dumps(data).encode("utf-8")
            req = urllib.request.Request(
                url, data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=15).read()
            log(f"[通知] Server 酱推送成功")
        except Exception as e:
            log(f"[通知] Server 酱推送失败: {e}")

    if webhook_url:
        try:
            data = {"content": text, "text": text}
            body = json.dumps(data).encode("utf-8")
            req = urllib.request.Request(
                webhook_url, data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=15).read()
            log(f"[通知] Webhook 推送成功")
        except Exception as e:
            log(f"[通知] Webhook 推送失败: {e}")


# ============================================================
# Token 有效期预检
# ============================================================

def decode_jwt_payload(token):
    """解析 JWT payload（仅 base64 解码，不验签），失败返回空 dict"""
    try:
        parts = token.split(".")
        if len(parts) < 3:
            return {}
        seg = parts[1]
        seg += "=" * (-len(seg) % 4)
        return json.loads(base64.urlsafe_b64decode(seg.encode("ascii")))
    except Exception:
        return {}


def token_remaining_days(token):
    """
    返回 (剩余天数, 是否已过期)。
    无法解析 exp 时返回 (None, False)，由调用方决定跳过检查。
    """
    exp = decode_jwt_payload(token).get("exp")
    if not exp:
        return None, False
    try:
        remain = (float(exp) - time.time()) / 86400.0
    except (TypeError, ValueError):
        return None, False
    return remain, remain <= 0


def fmt_ts(ts):
    return datetime.datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M:%S")


# ============================================================
# CodeBuddy (WorkBuddy) 签到
# ============================================================

CB_API_HOST = "https://www.codebuddy.cn"
CB_STATUS_URL = f"{CB_API_HOST}/v2/billing/meter/checkin-activity-status"
CB_CHECKIN_URL = f"{CB_API_HOST}/v2/billing/meter/daily-checkin"


def _is_token_expired(status_code, resp):
    """检测 Token 是否过期/失效"""
    if status_code in (401, 403):
        return True
    if isinstance(resp, dict):
        code = resp.get("code", resp.get("Code", 0))
        msg = str(resp.get("msg", resp.get("message", "")))
        if code in (401, 403, 4001, 4003) or "token" in msg.lower() or "unauthorized" in msg.lower():
            return True
    return False


def _payload(resp):
    """安全提取响应中的 data 字段（兼容 data 为 null / 非对象的情况）"""
    if not isinstance(resp, dict):
        return {}
    data = resp.get("data", resp)
    return data if isinstance(data, dict) else {}


def _is_checked_in(data, today):
    """判断今日是否已签到，兼容 checkin_dates 为 null / 非列表的情况"""
    if data.get("today_checked_in", False):
        return True
    dates = data.get("checkin_dates")
    return isinstance(dates, list) and today in dates


def build_headers(token):
    """构造 CodeBuddy 请求头"""
    return {
        "Accept": "application/json, text/plain, */*",
        "Authorization": f"Bearer {token}",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36"
        ),
    }


def codebuddy_checkin(token):
    """CodeBuddy / WorkBuddy 每日签到，返回 (success, msg, already_checked_in)"""
    log("=" * 50)
    log("开始 CodeBuddy 签到")

    headers = build_headers(token)

    # 1. 查询签到状态
    log("查询签到状态...")
    status_code, resp = post_json(CB_STATUS_URL, headers)
    log(f"状态查询响应: HTTP {status_code} - {json.dumps(resp, ensure_ascii=False)[:300]}")

    if _is_token_expired(status_code, resp):
        log("[CodeBuddy] Token 已过期或失效，请重新提取")
        return False, "Token 已过期，请重新提取并更新 Secrets", False

    if status_code != 200:
        log(f"[CodeBuddy] 状态查询失败: HTTP {status_code}")
        return False, f"状态查询失败 (HTTP {status_code})", False

    data = _payload(resp)
    today = datetime.date.today().isoformat()

    if _is_checked_in(data, today):
        streak = data.get("streak_days") or "未知"
        log(f"[CodeBuddy] 今日已签到，连续 {streak} 天")
        return True, f"今日已签到，连续 {streak} 天", True

    # 2. 执行签到
    log("今日未签到，正在签到...")
    status_code, resp = post_json(CB_CHECKIN_URL, headers)
    log(f"签到响应: HTTP {status_code} - {json.dumps(resp, ensure_ascii=False)[:300]}")

    if _is_token_expired(status_code, resp):
        log("[CodeBuddy] Token 已过期或失效，请重新提取")
        return False, "Token 已过期，请重新提取", False

    if status_code != 200:
        log(f"[CodeBuddy] 签到失败: HTTP {status_code}")
        return False, f"签到失败 (HTTP {status_code})", False

    # 3. 二次确认
    time.sleep(2)
    status_code2, resp2 = post_json(CB_STATUS_URL, headers)
    data2 = _payload(resp2) if status_code2 == 200 else {}

    if _is_checked_in(data2, today):
        streak = data2.get("streak_days") or "未知"
        log(f"[CodeBuddy] 签到成功! 连续 {streak} 天")
        return True, f"签到成功! 连续 {streak} 天", False
    else:
        log(f"[CodeBuddy] 签到后未确认，返回: {json.dumps(resp, ensure_ascii=False)[:200]}")
        return False, "签到后未确认，请手动检查", False


# ============================================================
# Trae CN 签到
# ============================================================

TRAE_API_HOST = "https://api.trae.cn"
TRAE_STATUS_URL = f"{TRAE_API_HOST}/trae/api/v2/ug/checkin_credits/status"
TRAE_CLAIM_URL = f"{TRAE_API_HOST}/trae/api/v2/ug/checkin_credits/claim"


def build_trae_headers(token):
    """
    与 Trae 客户端请求头保持一致。
    claim 接口对缺失部分客户端头会返回 code=1001（认证失败），因此尽量带全。
    """
    return {
        "authorization": f"Cloud-IDE-JWT {token}",
        "x-cloudide-token": token,
        "content-type": "application/json",
        "accept": "*/*",
        "accept-language": "zh-CN",
        "user-agent": "VSCode 1.107.1 (TRAE SOLO CN)",
        "vscode-sessionid": os.environ.get(
            "TRAE_SESSION_ID",
            "8758081559c89d65e3a3d68d43993742fa8dd165575a70377d01c0e2523431d1",
        ),
        "x-market-client-id": "VSCode 1.107.1",
        "x-market-user-id": os.environ.get(
            "TRAE_MARKET_USER_ID", "dada69c0-94df-4095-9b1a-f5f982291cca"
        ),
        "x-user-region": "CN",
        "x-device-id": os.environ.get("TRAE_DEVICE_ID", "2350079311680379"),
        "x-device-brand": os.environ.get("TRAE_DEVICE_BRAND", "TM1707"),
        "x-device-type": os.environ.get("TRAE_DEVICE_TYPE", "windows"),
        "x-os-version": os.environ.get("TRAE_OS_VERSION", "Windows 11 Pro"),
        "x-app-version": "0.2.2",
        "app-version": "0.2.2",
        "package-type": "stable_cn",
        "x-lscbd-aid": "787976",
        "x-lscbd-platform": "windows",
        "x-lgw-req-sdk-type": "3",
        "x-request-id": str(uuid.uuid4()),
        "x-tt-trace-id": f"00-{uuid.uuid4().hex}-{uuid.uuid4().hex[:16]}-01",
    }


def post_trae(url, token, timeout=30, retries=2):
    """Trae POST，body 固定 req_source=2；每次重试重新生成 request-id"""
    body = json.dumps({"req_source": 2}).encode("utf-8")
    last_err = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            url, data=body, headers=build_trae_headers(token), method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                try:
                    return resp.status, json.loads(raw)
                except json.JSONDecodeError:
                    return resp.status, {"raw": raw}
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace") if e.fp else ""
            try:
                return e.code, json.loads(raw)
            except (json.JSONDecodeError, ValueError):
                return e.code, {"raw": raw}
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(2)
    return 0, {"error": str(last_err)}


def trae_checkin(token):
    """Trae CN 每日签到，返回 (success, msg, already_checked_in)"""
    log("=" * 50)
    log("开始 Trae 签到")

    # 1. 查询签到状态
    log("查询签到状态...")
    status_code, resp = post_trae(TRAE_STATUS_URL, token)
    log(f"状态查询响应: HTTP {status_code} - {json.dumps(resp, ensure_ascii=False)[:300]}")

    if status_code == 0:
        return False, f"网络错误: {resp.get('error', '')}", False
    if status_code != 200:
        return False, f"状态查询失败 (HTTP {status_code})", False
    if resp.get("code") == 1001:
        return False, "认证失败 (1001)，Token 可能已失效", False
    if not resp.get("enable", True):
        return True, "当前账号未开放签到活动", True
    if resp.get("checked_in") or resp.get("did_checked_in"):
        credits = resp.get("credits", "-")
        log(f"[Trae] 今日已签到，积分 {credits}")
        return True, f"今日已签到，积分 {credits}", True

    # 2. 执行签到
    log("今日未签到，正在签到...")
    status_code, resp = post_trae(TRAE_CLAIM_URL, token)
    log(f"签到响应: HTTP {status_code} - {json.dumps(resp, ensure_ascii=False)[:300]}")

    if status_code == 0:
        return False, f"网络错误: {resp.get('error', '')}", False
    if resp.get("code") == 1001:
        return False, "认证失败 (1001)，Token 可能已失效", False
    if status_code != 200 or resp.get("code", 0) != 0:
        return False, f"签到失败: {json.dumps(resp, ensure_ascii=False)[:160]}", False

    # 3. 二次确认
    time.sleep(2)
    status_code2, resp2 = post_trae(TRAE_STATUS_URL, token)
    if status_code2 == 200 and (resp2.get("checked_in") or resp2.get("did_checked_in")):
        credits = resp2.get("credits", "-")
        extra = resp2.get("extra_credits")
        detail = f"签到成功，积分 {credits}"
        if extra:
            detail += f"（额外 {extra}）"
        log(f"[Trae] {detail}")
        return True, detail, False

    log(f"[Trae] 签到后未确认，返回: {json.dumps(resp, ensure_ascii=False)[:200]}")
    return False, "签到后未确认，请手动检查", False


# ============================================================
# 多平台汇总
# ============================================================

def run_one(name, token, func, warn_days):
    """执行单个平台签到，返回结果 dict"""
    result = {"name": name, "ok": None, "already": True, "msg": "", "warning": ""}

    if not token:
        log(f"[{name}] 未配置 Token，跳过")
        result["msg"] = "未配置 Token"
        return result

    remain, expired = token_remaining_days(token)
    if remain is not None:
        exp_ts = decode_jwt_payload(token).get("exp")
        log(f"[{name} Token] 到期时间: {fmt_ts(exp_ts)}（剩余 {remain:.1f} 天）")
        if expired:
            result["ok"] = False
            result["already"] = False
            result["msg"] = f"Token 已于 {fmt_ts(exp_ts)} 过期"
            return result
        if remain < warn_days:
            result["warning"] = f"Token 仅剩 {remain:.1f} 天（{fmt_ts(exp_ts)} 到期）"

    try:
        ok, msg, already = func(token)
    except Exception as e:
        log(f"[{name}] 异常: {e}")
        ok, msg, already = False, f"异常: {e}", False

    result.update(ok=ok, msg=msg, already=already)
    return result


def status_text(result):
    """标题用纯文字状态，微信通知不支持 emoji，会直接丢掉"""
    if result["ok"] is None:
        return "未配置"
    return "成功" if result["ok"] else "失败"


def main():
    log("=" * 60)
    log("CodeBuddy + Trae 自动签到")
    log("=" * 60)

    cb_token = os.environ.get("CODEBUDDY_TOKEN", "").strip()
    trae_token = os.environ.get("TRAE_TOKEN", "").strip()
    # Trae token 可能被完整粘贴为 "Cloud-IDE-JWT xxx"
    if trae_token.lower().startswith("cloud-ide-jwt "):
        trae_token = trae_token[len("cloud-ide-jwt "):].strip()
    sc_key = os.environ.get("SC_KEY", "").strip()
    webhook_url = os.environ.get("WEBHOOK_URL", "").strip()

    if not cb_token and not trae_token:
        log("[错误] CODEBUDDY_TOKEN 与 TRAE_TOKEN 均未配置")
        sys.exit(1)

    try:
        warn_days = float(os.environ.get("TOKEN_WARN_DAYS", "3"))
    except ValueError:
        warn_days = 3.0

    results = [
        run_one("CodeBuddy", cb_token, codebuddy_checkin, warn_days),
        run_one("Trae", trae_token, trae_checkin, warn_days),
    ]

    # 简洁标题：一眼看出两个平台的成功/失败（未配置表示没有对应 Token）
    title = f"签到｜CodeBuddy{status_text(results[0])}  Trae{status_text(results[1])}"

    # 正文逐行列出明细
    lines = []
    need_push = False
    all_ok = True
    for r in results:
        if r["ok"] is None:
            continue
        state = "成功" if r["ok"] else "失败"
        lines.append(f"{r['name']}: {state} - {r['msg']}")
        if not r["ok"]:
            all_ok = False
            need_push = True
        elif not r["already"]:
            need_push = True
        if r["warning"]:
            lines.append(f"提醒: {r['name']} {r['warning']}")
            need_push = True

    body = "\n".join(lines)

    log("=" * 60)
    log("签到结果汇总:")
    log(title)
    log(body)
    log("=" * 60)

    if need_push and (sc_key or webhook_url):
        log("检测到需要通知的事件，正在推送...")
        push_notification(title, body, sc_key, webhook_url)
    elif not need_push:
        log("今日均已签到或未配置，无需推送通知")

    # 任一已配置平台失败则以非零码退出，让 Actions 变红
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
