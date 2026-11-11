"""Render review notes. Markdown is a dev-only dependency, not a server dependency."""
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
tooling = root / 'artifacts/api-design/tooling'
if tooling.exists():
    sys.path.insert(0, str(tooling))
import markdown

docs = root / 'docs/api-design'
text = (docs / 'README.md').read_text(encoding='utf-8-sig')
html = markdown.markdown(text, extensions=['tables', 'fenced_code'])
css = '''body{margin:0;background:#fafafa;color:#27272a;font:15px/1.8 "Segoe UI","Microsoft YaHei",sans-serif}main{max-width:1060px;margin:auto;padding:36px 24px 80px}nav{display:flex;gap:20px;flex-wrap:wrap;margin-bottom:24px}a{color:#1d4ed8}h1{font-size:28px;line-height:1.4}h2{margin-top:36px;font-size:21px}table{border-collapse:collapse;width:100%;font-size:13px;display:block;overflow-x:auto}td,th{padding:10px 14px;border:1px solid #e4e4e7;vertical-align:top;text-align:left}th{background:#f4f4f5}code{background:#f4f4f5;border-radius:4px;padding:2px 4px;font-size:13px;overflow-wrap:anywhere}pre{padding:16px;border:1px solid #e4e4e7;background:white;border-radius:8px;overflow:auto}pre code{background:transparent;overflow-wrap:normal}li{margin:8px 0}p,td{overflow-wrap:anywhere}'''
(docs / 'design.html').write_text('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>设计决策 · ComfyUI2API</title><style>' + css + '</style></head><body><main><nav><a href="/docs">← Swagger API 草案</a><a href="/openapi.json?download=true">下载 OpenAPI JSON</a></nav>' + html + '</main></body></html>', encoding='utf8')
print('Rendered design.html')
