"""Render the canonical privacy statement as a dependency-free GitHub Pages site."""
from html import escape
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def inline(markdown):
    value = escape(markdown)
    value = re.sub(r'\[([^\]]+)\]\((https://[^)]+)\)', r'<a href="\2">\1</a>', value)
    value = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', value)
    return re.sub(r'`([^`]+)`', r'<code>\1</code>', value)


def render(markdown):
    blocks = []
    for block in markdown.strip().split('\n\n'):
        block = block.strip()
        if block.startswith('# '):
            blocks.append('<h1>' + inline(block[2:]) + '</h1>')
        elif block.startswith('## '):
            blocks.append('<h2>' + inline(block[3:]) + '</h2>')
        else:
            blocks.append('<p>' + inline(' '.join(block.splitlines())) + '</p>')
    return '\n    '.join(blocks)


def main():
    body = render((ROOT / 'PRIVACY_POLICY.md').read_text(encoding='utf-8'))
    output = ROOT / 'docs'
    output.mkdir(exist_ok=True)
    template = '''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <meta name="description" content="Privacy policy for Harbor Mail, a local Windows email client.">
  <title>Privacy Policy | Harbor Mail</title>
  <style>
    :root{color-scheme:light;--bg:#f1f5f5;--paper:#fff;--ink:#20313b;--subtle:#5a6e77;--accent:#246a74;--line:#d7e2e4;--code:#eef5f5}
    @media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#111c25;--paper:#1b2933;--ink:#edf6f7;--subtle:#aebec5;--accent:#7dced0;--line:#344c56;--code:#293e49}}
    *{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.75 system-ui,-apple-system,"Segoe UI",sans-serif}
    header{border-bottom:1px solid var(--line);background:var(--paper)}.topbar{max-width:880px;margin:auto;padding:18px 24px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;gap:16px}
    .brand{font-size:20px;letter-spacing:-.045em;font-weight:800;color:var(--accent);text-decoration:none}.topbar>a:last-child{font-size:13px;font-weight:650;color:var(--subtle)}
    article{max-width:824px;background:var(--paper);padding:54px 60px;border:1px solid var(--line);border-radius:18px;margin:44px auto 30px}
    h1{font-size:clamp(32px,5vw,46px);letter-spacing:-.045em;line-height:1.12;margin:0 0 22px}h2{font-size:23px;letter-spacing:-.025em;line-height:1.3;padding-top:24px;border-top:1px solid var(--line);margin:34px 0 12px}
    p{margin:0 0 18px}article>p:first-of-type{font-size:14px;color:var(--subtle);margin-bottom:24px}a{color:var(--accent);text-underline-offset:3px;overflow-wrap:anywhere}
    code{font:0.9em ui-monospace,Consolas,monospace;background:var(--code);border-radius:4px;padding:2px 5px;overflow-wrap:anywhere}
    footer{max-width:824px;text-align:center;margin:0 auto 42px;padding:0 24px;color:var(--subtle);font-size:13px}
    @media(max-width:880px){article{margin:24px 16px;padding:32px 26px;border-radius:12px}.topbar{padding:14px 19px}}
    @media print{body,header,article{background:white;color:black}.topbar,footer{display:none}article{border:0;margin:0;padding:0;max-width:none}a{color:black}}
  </style>
</head>
<body>
  <header><div class="topbar"><a class="brand" href="./">harbor mail</a><a href="https://github.com/Coding-Oafs/HarborMail">Project on GitHub</a><a href="./open/">Open Harbor Mail</a></div></header>
  <main><article aria-label="Harbor Mail privacy policy">
    __BODY__
  </article></main>
  <footer>Harbor Mail · Coding-Oafs</footer>
</body>
</html>
'''
    (output / 'index.html').write_text(template.replace('__BODY__', body), encoding='utf-8', newline='\n')
    (output / '.nojekyll').touch()


if __name__ == '__main__':
    main()
