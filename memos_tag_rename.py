import re
from flask import Flask, request, render_template_string
import requests

app = Flask(__name__)

# ---------- 极简前端 ----------
PAGE = """
<!doctype html>
<html>
<head><meta charset="utf-8"><title>Memos 批量改标签</title></head>
<body style="font-family:system-ui;max-width:720px;margin:40px auto;">
  <h2>Memos 批量改标签</h2>
  <form method="post">
    Memos URL：<input name="base" size="40" value="{{ base or '' }}" placeholder="https://memos.example.com"><br><br>
    访问令牌：<input name="token" size="40" type="password" value="{{ token or '' }}"><br><br>
    旧标签（不含#）：<input name="old" value="{{ old or '' }}"><br><br>
    新标签（不含#）：<input name="new" value="{{ new or '' }}"><br><br>
    <button type="submit">开始替换</button>
  </form>
  {% if log %}<pre style="background:#f4f4f4;padding:16px;">{{ log }}</pre>{% endif %}
</body>
</html>
"""

# ---------- 核心逻辑 ----------
def detect_api_base(session, root):
    """检测 /api/v1 还是 /api，返回基础 URL"""
    for path in ("/api/v1", "/api"):
        try:
            r = session.get(f"{root.rstrip('/')}{path}/memos", params={"pageSize": 1}, timeout=10)
            if r.status_code == 200:
                return root.rstrip("/") + path
        except Exception:
            pass
    raise RuntimeError("无法识别 API 路径，请确认 Memos URL 是否正确")

def list_memos_by_tag(session, api_base, tag):
    """分页获取所有含指定 tag 的 memo"""
    memos, token = [], None
    while True:
        params = {"pageSize": 100, "filter": f'tag == "{tag}"'}
        if token:
            params["pageToken"] = token
        r = session.get(f"{api_base}/memos", params=params, timeout=15)
        r.raise_for_status()
        data = r.json()
        memos.extend(data.get("memos", []))
        token = data.get("nextPageToken")
        if not token:
            break
    return memos

def replace_tag(content, old_tag, new_tag):
    """替换内容中的 #old_tag 为 #new_tag，同时处理子标签 #old_tag/xxx"""
    # 匹配 #old_tag 后面是空白、结尾或 / 的情况，避免误伤 #old_tag_extra
    pattern = re.compile(r"#" + re.escape(old_tag) + r"(?=[/\s]|$)")
    return pattern.sub("#" + new_tag, content)

def patch_memo_content(session, api_base, uid, new_content):
    """PATCH 更新 memo 内容，使用 updateMask=content"""
    r = session.patch(
        f"{api_base}/memos/{uid}",
        params={"updateMask": "content"},
        json={"content": new_content},
        timeout=15,
    )
    r.raise_for_status()
    return r.json()

# ---------- Web 路由 ----------
@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "GET":
        return render_template_string(PAGE)

    base = request.form["base"].strip()
    token = request.form["token"].strip()
    old_tag = request.form["old"].strip().lstrip("#")
    new_tag = request.form["new"].strip().lstrip("#")

    if not all([base, token, old_tag, new_tag]):
        return render_template_string(PAGE, log="请填写全部字段。")

    log_lines = []
    try:
        with requests.Session() as s:
            s.headers["Authorization"] = f"Bearer {token}"
            api_base = detect_api_base(s, base)
            log_lines.append(f"识别到 API 基础路径：{api_base}")

            memos = list_memos_by_tag(s, api_base, old_tag)
            log_lines.append(f"找到 {len(memos)} 条包含 #{old_tag} 的 memo。")

            for m in memos:
                uid = m.get("uid") or m.get("name", "").split("/")[-1]
                old_content = m.get("content", "")
                new_content = replace_tag(old_content, old_tag, new_tag)
                if new_content == old_content:
                    log_lines.append(f"  · {uid} 内容未变化，跳过")
                    continue
                patch_memo_content(s, api_base, uid, new_content)
                log_lines.append(f"  · {uid} 已更新")

        log_lines.append("全部完成。")
    except Exception as e:
        log_lines.append(f"出错：{e}")

    return render_template_string(
        PAGE, base=base, token=token, old=old_tag, new=new_tag, log="\n".join(log_lines)
    )

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
    