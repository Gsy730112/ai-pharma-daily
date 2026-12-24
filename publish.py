# -*- coding: utf-8 -*-
"""AI 制药行业每日动态 · GitHub Pages 静态站发布器

从 QQ 邮箱 IMAP 读取定时任务发出的日报 Markdown，生成完整静态站：
index.html + articles/YYYY-MM-DD.html + articles.json + assets/ + CNAME。
零第三方依赖；以 date 为幂等键，保留历史，内容未变不重写。

本地首次全量构建：
  python publish.py --days 60 --out .
GitHub Actions 每日增量发布：
  python publish.py --days 3 --out .
"""
import argparse
import email
import hashlib
import html
import imaplib, ssl
from datetime import timezone
from email.utils import parseaddr
import json
import os
import re
import sys
from datetime import date as _date, datetime, timedelta
from email.header import decode_header
from email.utils import parsedate_to_datetime
from pathlib import Path

IMAP_HOST, IMAP_PORT = "imap.qq.com", 993
SENDER = os.environ.get("MAIL_USER", "")
DOMAIN = "gsy730112.github.io/ai-pharma-daily"
SITE_TITLE = "AI 制药行业每日动态"
MAX_ARTICLES = 400
LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")
SRC_HEAD = re.compile(r"^##\s*.*(信息来源|参考资料|来源|参考链接|引用来源)")


# ---------- 纯函数：识别 / 解析 / 渲染 ----------

def dec(s):
    try:
        return "".join(p.decode(e or "utf-8") if isinstance(p, bytes) else p
                       for p, e in decode_header(s or ""))
    except Exception:
        return str(s or "")


def is_daily_article(msg, plain):
    """发件人 + Markdown 文章结构 + 来源链接 + 篇幅 + 中文正文。
    不依赖主题关键词（标题多为文学化短句），也不依赖固定来源标题。"""
    if not SENDER or parseaddr(msg.get('From',''))[1].lower()!=SENDER.lower():
        return False
    subj = dec(msg.get("Subject", ""))
    if any(k in subj for k in ("【刷B站日报】", "【名单】", "【提醒】")):
        return False
    t = plain.lstrip()
    if not (t.startswith("# ") and len(t) > 1200 and LINK_RE.search(t)):
        return False
    title=t.splitlines()[0].lstrip('# ').strip()
    if title != subj.strip() or not re.search('制药|药物|医药|临床|新药|FDA|生物科技',t,re.I):return False
    if len(LINK_RE.findall(t))<2 or re.search(r'@|授权码|密码|私聊|学号|ghp_|github_pat_|(?<!\d)1[3-9]\d{9}(?!\d)',re.sub(r'https?://\S+','',t)):return False
    return bool(re.search(r"[\u4e00-\u9fff]", t[:500]))


def get_plain(msg):
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                return (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore")
    elif msg.get_content_type() == "text/plain":
        return (msg.get_payload(decode=True) or b"").decode("utf-8", errors="ignore")
    return ""


def parse_internal_date(meta):
    m = re.search(r'INTERNALDATE "([^"]+)"', meta)
    if not m:
        return None
    try:
        return parsedate_to_datetime(m.group(1)).astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    except Exception:
        return None


def source_start(lines):
    for i, ln in enumerate(lines):
        if SRC_HEAD.match(ln.strip()):
            return i
    i, n = len(lines) - 1, len(lines)
    while i >= 1:
        t = lines[i].strip()
        if not t or LINK_RE.search(t):
            i -= 1
            continue
        break
    return max(i + 1, n - 40, 1)


def parse_markdown(md):
    lines = md.splitlines()
    title = lines[0].lstrip("# ").strip()
    cut = source_start(lines)
    blocks, sources, lead = [], [], ""
    for ln in lines[1:cut]:
        t = ln.strip()
        if not t:
            continue
        if t.startswith("## "):
            blocks.append(("h2", t[3:].strip()))
        elif t.startswith("# "):
            blocks.append(("h2", t[2:].strip()))
        elif t.startswith("- "):
            blocks.append(("li", t[2:].strip()))
        else:
            if not lead and not blocks:
                lead = t
            else:
                blocks.append(("p", t))
    for ln in lines[cut:]:
        for name, url in LINK_RE.findall(ln):
            sources.append((name, url))
    return {"title": title, "lead": lead, "blocks": blocks, "sources": sources}


def inline_md(s):
    s = html.escape(s, quote=True)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\[(.+?)\]\((https?://[^)]+)\)",
               r'<a href="\2" rel="noopener noreferrer">\1</a>', s)
    return s


def atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(str(tmp), str(path))


def write_if_changed(path, text):
    p = Path(path)
    if p.exists() and hashlib.md5(p.read_text(encoding="utf-8").encode()).hexdigest() == \
            hashlib.md5(text.encode()).hexdigest():
        return False
    atomic_write(p, text)
    return True


CSS = """\
:root{--bg:#f5f6f8;--card:#fff;--ink:#1f2328;--mute:#66707b;--line:#e5e8ec;
--blue:#1f4e79;--blue-soft:#eaf1f8;--accent:#2563eb;--radius:14px}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--ink)}
body{font:16px/1.8 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.wrap{max-width:760px;margin:0 auto;padding:0 16px 56px}
.top{background:var(--card);border-bottom:1px solid var(--line)}
.top .inner{max-width:760px;margin:0 auto;padding:22px 16px 18px}
.brand{font-size:13px;letter-spacing:.08em;color:var(--blue);font-weight:600}
.top h1{margin:6px 0 4px;font-size:26px;line-height:1.35;letter-spacing:-.01em}
.top p{margin:0;color:var(--mute);font-size:14px}
.tools{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:18px 0 8px}
.search{flex:1;min-width:180px;padding:10px 14px;border:1px solid var(--line);border-radius:10px;
background:var(--card);font-size:15px;color:var(--ink);outline:none}
.search:focus{border-color:var(--accent)}
.pill{padding:7px 12px;border:1px solid var(--line);border-radius:999px;background:var(--card);
font-size:13px;color:var(--mute);cursor:pointer}
.pill.on{background:var(--blue);border-color:var(--blue);color:#fff}
.meta{font-size:13px;color:var(--mute);margin:4px 0 14px}
.list{display:grid;gap:10px}
.edition{display:block;padding:16px 18px;background:var(--card);border:1px solid var(--line);
border-radius:var(--radius);color:var(--ink);transition:border-color .15s,transform .15s}
.edition:hover{border-color:var(--accent);text-decoration:none;transform:translateY(-1px)}
.edition time{display:block;font-size:12px;color:var(--mute);font-variant-numeric:tabular-nums;margin-bottom:4px}
.edition .t{display:block;font-size:17px;font-weight:650;line-height:1.45}
.edition .s{display:block;margin-top:6px;font-size:13px;color:var(--mute);
overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.edition .n{display:block;margin-top:8px;font-size:12px;color:var(--blue)}
.empty{padding:30px;text-align:center;color:var(--mute);background:var(--card);
border:1px solid var(--line);border-radius:var(--radius)}
.readnav{display:flex;gap:14px;align-items:center;padding:14px 16px;margin:0 -16px 8px;
border-bottom:1px solid var(--line);font-size:14px}
.readnav .sp{flex:1}
.readmeta{font-size:13px;color:var(--mute);margin:10px 0}
.reader{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
padding:26px 28px;margin:12px 0}
.reader h1{margin:0 0 16px;font-size:25px;line-height:1.4}
.reader .lead{background:var(--blue-soft);border-left:3px solid var(--blue);
padding:14px 16px;border-radius:0 8px 8px 0;margin:0 0 24px;font-size:15px}
.reader h2{margin:28px 0 10px;padding-left:11px;border-left:4px solid var(--blue);
font-size:18px;line-height:1.45}
.reader p{margin:0 0 14px}
.reader ol{padding-left:20px;font-size:13px;color:var(--mute);line-height:1.9}
.reader ol a{word-break:break-word}
.foot{color:#98a0aa;font-size:12px;text-align:center;margin-top:26px;line-height:1.9}
footer{border-top:1px solid var(--line);margin-top:26px;padding-top:16px;color:var(--mute);font-size:12px}
@media(max-width:640px){
  body{font-size:15px}.top .inner{padding:16px 14px}.top h1{font-size:21px}
  .wrap{padding:0 12px 40px}.reader{padding:18px 16px;border-radius:10px}
  .reader h1{font-size:20px}.reader .lead{font-size:14px;padding:12px}
  .reader h2{font-size:16px;margin-top:22px}.edition{padding:13px 14px}
  .edition .t{font-size:16px}.pill{padding:6px 10px}
  .readnav{margin:0 -12px 6px;font-size:13px}
}
"""

JS = """\
(function(){
  var q=document.getElementById('q'), cards=[].slice.call(document.querySelectorAll('.edition'));
  var year='all', btns=[].slice.call(document.querySelectorAll('.pill[data-year]'));
  function apply(){
    var s=(q?q.value:'').trim().toLowerCase(), shown=0;
    cards.forEach(function(c){
      var okYear=(year==='all'||c.dataset.date.indexOf(year)===0);
      var okText=(!s||(c.dataset.text||'').toLowerCase().indexOf(s)>=0);
      var ok=okYear&&okText; c.style.display=ok?'':'none'; if(ok)shown++;
    });
    var e=document.getElementById('empty'); if(e) e.style.display=shown?'none':'block';
  }
  btns.forEach(function(b){b.onclick=function(){
    btns.forEach(function(x){x.classList.remove('on')}); b.classList.add('on');
    year=b.dataset.year; apply();
  }});
  if(q) q.addEventListener('input',apply);
  apply();
})();
"""


def esc(s):
    return html.escape(str(s), quote=True)


def render_article(data, day, prev_item, next_item):
    out = ['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           '<meta name="description" content="%s">' % esc(data["lead"][:120]),
           '<title>%s · %s</title><link rel="stylesheet" href="../assets/style.css"></head><body>'
           % (esc(data["title"]), SITE_TITLE),
           '<div class="top"><div class="inner"><div class="brand">%s</div>'
           '<h1><a href="../index.html" style="color:inherit">%s</a></h1>'
           '<p>独立归档 · 全文阅读 · 按日期归档</p></div></div><main class="wrap">'
           % (esc(SITE_TITLE), esc(data["title"])),
           '<nav class="readnav"><a href="../index.html">‹ 全部文章</a><span class="sp"></span>']
    if prev_item:
        out.append('<a href="%s.html">← 上一篇</a>' % prev_item["date"])
    if next_item:
        out.append('<a href="%s.html">下一篇 →</a>' % next_item["date"])
    out.append('</nav><article class="reader">')
    out.append('<div class="readmeta">%s · %s · 来源 %d 条</div>'
               % (esc(SITE_TITLE), day, len(data["sources"])))
    out.append('<h1>%s</h1>' % inline_md(data["title"]))
    if data["lead"]:
        out.append('<p class="lead">%s</p>' % inline_md(data["lead"]))
    for kind, text in data["blocks"]:
        if kind == "h2":
            out.append("<h2>%s</h2>" % inline_md(text))
        else:
            out.append("<p>%s</p>" % inline_md(text))
    if data["sources"]:
        out.append("<h2>信息来源</h2><ol>")
        for name, url in data["sources"]:
            out.append('<li><a href="%s" rel="noopener noreferrer">%s</a></li>'
                       % (esc(url), inline_md(name)))
        out.append("</ol>")
    out.append('</article><footer>本站为 %s 的独立归档，'
               '原有邮件推送继续保留。域名 %s</footer></main></body></html>'
               % (esc(SITE_TITLE), DOMAIN))
    return "\n".join(out)


def render_index(items):
    years = sorted({a["date"][:4] for a in items}, reverse=True)
    pills = ['<button class="pill on" data-year="all">全部</button>']
    pills += ['<button class="pill" data-year="%s">%s</button>' % (y, y) for y in years]
    cards = []
    for a in items:
        cards.append('<a class="edition" href="articles/%s.html" data-date="%s" '
                     'data-text="%s"><time>%s</time><span class="t">%s</span>'
                     '<span class="s">%s</span><span class="n">%s · 来源 %d 条</span></a>'
                     % (a["date"], a["date"], esc(a["title"] + " " + a["summary"]),
                        a["date"], esc(a["title"]), esc(a["summary"]),
                        SITE_TITLE, a["sources"]))
    return '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="AI 制药行业每日动态独立归档，按日期倒序收录全文">
<title>%s · 历史文章归档</title><link rel="stylesheet" href="assets/style.css"></head><body>
<div class="top"><div class="inner"><div class="brand">%s · %s</div>
<h1>每日文章归档</h1><p>AI 制药行业动态，自 2026 年 11 月 11 日起收录全文</p></div></div>
<main class="wrap">
<div class="tools"><input id="q" class="search" type="search" placeholder="搜索标题或导语…" aria-label="搜索文章">%s</div>
<div class="meta">共 %d 篇 · 最近更新 %s · 按日期倒序</div>
<div class="list" id="list">%s</div>
<div class="empty" id="empty" style="display:none">没有匹配的文章</div>
<footer>%s</footer>
</main><script src="assets/app.js"></script></body></html>''' % (
        esc(SITE_TITLE), esc(SITE_TITLE), DOMAIN, "".join(pills),
        len(items), items[0]["date"] if items else "-", "".join(cards), DOMAIN)


# ---------- 主流程 ----------

def fetch_mail(days):
    # 公开仓库禁止存放凭据文件，只从环境变量（GitHub Secrets）读取
    user = os.environ.get("MAIL_USER")
    code = os.environ.get("MAIL_CODE")
    if not user or not code:
        raise RuntimeError("缺少邮箱凭据：设置 MAIL_USER / MAIL_CODE 仓库 Secrets")
    since = (_date.today() - timedelta(days=days)).strftime("%d-%b-%Y")
    M = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, ssl_context=ssl.create_default_context(), timeout=40)
    M.login(user, code)
    if M.select("INBOX", readonly=True)[0]!="OK":raise RuntimeError("IMAP EXAMINE failed")
    status, d = M.uid("search",None,"SINCE",since,"FROM",user)
    if status!="OK":raise RuntimeError("IMAP search failed")
    ids = d[0].split()
    found = {}
    for num in ids:
        _, dd = M.uid("fetch",num, "(INTERNALDATE BODY.PEEK[])")
        if not dd or not isinstance(dd[0], tuple):
            continue
        meta = dd[0][0].decode() if isinstance(dd[0][0], bytes) else str(dd[0][0])
        day = parse_internal_date(meta)
        if not day:
            continue
        msg = email.message_from_bytes(dd[0][1])
        plain = get_plain(msg)
        if is_daily_article(msg, plain):
            if day in found and found[day]!=plain:raise RuntimeError("Ambiguous edition")
            found[day] = plain
    M.logout()
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=".", help="站点根目录")
    ap.add_argument("--days", type=int, default=7, help="回溯天数")
    ap.add_argument("--no-mail", action="store_true", help="跳过 IMAP，仅重建站点")
    args = ap.parse_args()
    root = Path(args.out)
    idx = root / "articles.json"
    old = json.loads(idx.read_text(encoding="utf-8")) if idx.exists() else {"articles": []}
    by_date = {a["date"]: a for a in old["articles"]}
    found = {} if args.no_mail else fetch_mail(args.days)
    added = changed = 0
    for day, md in sorted(found.items()):
        if day in by_date: continue
        data = parse_markdown(md.lstrip())
        if not data["title"] or not data["sources"]:
            continue
        rel = "articles/%s.html" % day
        if write_if_changed(root / rel, render_article(data, day, None, None)):
            changed += 1
        if day not in by_date:
            added += 1
        by_date[day] = {"date": day, "title": data["title"],
                        "summary": data["lead"][:60], "sources": len(data["sources"]),
                        "file": rel, "time": "%s 07:05" % day[5:]}
    items = sorted(by_date.values(), key=lambda a: a["date"], reverse=True)[:MAX_ARTICLES]

    # 重新渲染每篇的上/下一篇导航（仅当变化）
    for i, item in enumerate(items):
        p = root / item["file"]
        if not p.exists():
            continue
        src = p.read_text(encoding="utf-8")
        body = re.search(r"<article class=\"reader\">.*?</article>", src, re.S)
        if not body:
            continue
        prev_item = items[i + 1] if i + 1 < len(items) else None
        next_item = items[i - 1] if i > 0 else None
        nav = '<nav class="readnav"><a href="../index.html">‹ 全部文章</a><span class="sp"></span>'
        if prev_item:
            nav += '<a href="%s.html">← 上一篇</a>' % prev_item["date"]
        if next_item:
            nav += '<a href="%s.html">下一篇 →</a>' % next_item["date"]
        nav += '</nav>'
        new = re.sub(r"<nav class=\"readnav\">.*?</nav>", lambda m: nav, src, count=1, flags=re.S)
        write_if_changed(p, new)

    write_if_changed(root / "index.html", render_index(items))
    write_if_changed(root / "articles.json",
                     json.dumps({"updated_at": (datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M") if added else old.get("updated_at","")),
                                 "domain": DOMAIN, "articles": items},
                                ensure_ascii=False, indent=2) + "\n")
    write_if_changed(root / "assets" / "style.css", CSS)
    write_if_changed(root / "assets" / "app.js", JS)

    print("IMAP 识别:", len(found), "| 新增:", added, "| 正文变更:", changed,
          "| 归档总数:", len(items))
    print("PAGES_BUILD_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
