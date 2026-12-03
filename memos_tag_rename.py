import re
from flask import Flask, request, render_template_string
import requests

app = Flask(__name__)

# ---------- 极简暗黑主题前端 ----------
PAGE = """
<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>Memos 批量标签工具</title>
  <style>
    :root {
      --bg-body: #1a1b1e;
      --bg-card: #25262b;
      --text-main: #c1c2c5;
      --text-title: #ffffff;
      --border-color: #373a40;
      --input-bg: #1a1b1e;
      --btn-bg: #228be6;
      --btn-hover: #1c7ed6;
      --log-bg: #141517;
      --log-text: #a6a7ab;
    }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background-color: var(--bg-body);
      color: var(--text-main);
      margin: 0;
      display: flex;
      justify-content: center;
      padding: 40px 20px;
    }
    .container {
      background-color: var(--bg-card);
      padding: 30px 40px;
      border-radius: 12px;
      box-shadow: 0 4px 20px rgba(0,0,0,0.4);
      width: 100%;
      max-width: 700px;
      border: 1px solid var(--border-color);
    }
    h2 {
      color: var(--text-title);
      margin-top: 0;
      margin-bottom: 24px;
      text-align: center;
    }
    .form-group {
      margin-bottom: 18px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    label {
      font-size: 14px;
      font-weight: 500;
    }
    input {
      background-color: var(--input-bg);
      border: 1px solid var(--border-color);
      color: var(--text-title);
      padding: 10px 12px;
      border-radius: 6px;
      font-size: 14px;
      transition: border-color 0.2s;
    }
    input:focus {
      outline: none;
      border-color: var(--btn-bg);
    }
    button {
      background-color: var(--btn-bg);
      color: white;
      border: none;
      padding: 12px 20px;
      border-radius: 6px;
      font-size: 16px;
      font-weight: 600;
      cursor: pointer;
      width: 100%;
      margin-top: 10px;
      transition: background-color 0.2s;
    }
    button:hover {
      background-color: var(--btn-hover);
    }
    .log-box {
      margin-top: 24px;
      background-color: var(--log-bg);
      padding: 16px;
      border-radius: 8px;
      border: 1px solid var(--border-color);
      max-height: 400px;
      overflow-y: auto;
    }
    pre {
      margin: 0;
      font-family: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace;
      font-size: 13px;
      line-height: 1.6;
      color: var(--log-text);
      white-space: pre-wrap;
    }
  </style>
</head>
<body>
  <div class="container">
    <h2>Memos 批量标签工具</h2>
    <form method="post">
      <div class="form-group">
        <label>Memos URL</label>
        <input name="base" value="{{ base or '' }}" placeholder="例如：https://memos.example.com">
      </div>
      <div class="form-group">
        <label>访问令牌 (Access Token，请创建临时的访问授权并在使用后移除)</label>
        <input name="token" type="password" value="{{ token or '' }}" placeholder="memos_pat_...">
      </div>
      <div class="form-group">
        <label>旧标签（不含#）</label>
        <input name="old" value="{{ old or '' }}" placeholder="例如：aaa">
      </div>
      <div class="form-group">
        <label>新标签（不含#）</label>
        <input name="new" value="{{ new or '' }}" placeholder="留空则表示直接删除该标签">
      </div>
      <button type="submit">开始执行</button>
    </form>
    {% if log %}
    <div class="log-box">
      <pre>{{ log }}</pre>
    </div>
    {% endif %}
  </div>
</body>
</html>
"""

# ---------- 核心逻辑 ----------
def detect_api_and_version(session, root):
    """探测 API 路径，并返回对应的版本标识"""
    root = root.rstrip("/")
    for suffix in ("/api/v1", "/api"):
        if root.endswith(suffix):
            root = root[:-len(suffix)]
            break

    # 优先尝试新版 API (v26.10+)
    try:
        r = session.get(f"{root}/api/memos", params={"pageSize": 1}, timeout=10)
        if r.status_code == 200:
            return f"{root}/api", "new"
    except requests.exceptions.RequestException:
        pass

    # 尝试旧版 API (<= v0.33)
    try:
        r = session.get(f"{root}/api/v1/memos", params={"pageSize": 1}, timeout=10)
        if r.status_code == 200:
            return f"{root}/api/v1", "old"
    except requests.exceptions.RequestException:
        pass

    raise RuntimeError(
        "无法连接或识别 API 版本。\n"
        "请检查：\n"
        "1. Memos URL 是否正确（确保服务可访问）\n"
        "2. 访问令牌是否有效（若返回 401）\n"
        "3. 实例是否为标准部署（无自定义路由前缀）"
    )

def list_memos_by_tag(session, api_base, api_version, tag):
    """分页获取所有含指定 tag 的 memo（适配新旧 Filter 语法）"""
    memos, token = [], None
    
    if api_version == "new":
        filter_expr = f'"{tag}" in tags'
    else:
        filter_expr = f'tag == "{tag}"'

    while True:
        params = {"pageSize": 100, "filter": filter_expr}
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

def process_content(content, old_tag, new_tag):
    """根据新标签是否为空，执行替换或删除"""
    if new_tag:
        # 替换逻辑
        pattern = re.compile(r"#" + re.escape(old_tag) + r"(?=[/\s]|$)")
        return pattern.sub("#" + new_tag, content)
    else:
        # 删除逻辑：匹配标签及其后面的空格/制表符（不包含换行符），避免留下双空格
        pattern = re.compile(r"#" + re.escape(old_tag) + r"(?=[/\s]|$)[ \t]*")
        content = pattern.sub("", content)
        return content.strip()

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
    new_tag = request.form["new"].strip().lstrip("#") # 允许为空

    # 注意：这里去掉了对新标签 new_tag 的非空校验
    if not all([base, token, old_tag]):
        return render_template_string(PAGE, log="错误：请填写 URL、令牌和旧标签。")

    log_lines = []
    try:
        with requests.Session() as s:
            s.headers["Authorization"] = f"Bearer {token}"
            
            api_base, api_version = detect_api_and_version(s, base)
            v_name = "新版 (v26.10+)" if api_version == "new" else "旧版 (<= v0.33)"
            log_lines.append(f"✅ 连接成功！识别到 API：{api_base} ({v_name})")

            memos = list_memos_by_tag(s, api_base, api_version, old_tag)
            
            action_text = "替换" if new_tag else "删除"
            target_text = f"为 #{new_tag}" if new_tag else ""
            log_lines.append(f"🔍 找到 {len(memos)} 条包含 #{old_tag} 的 memo（准备{action_text}{target_text}）。\n")

            if not memos:
                log_lines.append("没有需要处理的记录。")
            else:
                for m in memos:
                    uid = m.get("uid") or m.get("name", "").split("/")[-1]
                    old_content = m.get("content", "")
                    new_content = process_content(old_content, old_tag, new_tag)
                    
                    if new_content == old_content:
                        log_lines.append(f"  · [{uid}] 内容未变化，跳过")
                        continue
                    
                    try:
                        patch_memo_content(s, api_base, uid, new_content)
                        log_lines.append(f"  · [{uid}] 已{action_text}")
                    except requests.exceptions.HTTPError as e:
                        log_lines.append(f"  · [{uid}] 更新失败: {e}")

                log_lines.append("\n🎉 全部处理完成。")
                
    except Exception as e:
        log_lines.append(f"\n❌ 出错：\n{str(e)}")

    return render_template_string(
        PAGE, base=base, token=token, old=old_tag, new=new_tag, log="\n".join(log_lines)
    )

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)