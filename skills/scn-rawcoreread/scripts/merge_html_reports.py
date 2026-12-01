import argparse
import os
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit, urlunsplit


class ReportParts(HTMLParser):
    def __init__(self, source, destination, prefix):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.destination = destination
        self.prefix = prefix
        self.body = []
        self.styles = []
        self.scripts = []
        self.in_body = False
        self.capture = None
        self.ids = set()

    def rewrite_link(self, value):
        if value.startswith("#"):
            return "#" + self.prefix + value[1:]
        parts = urlsplit(value)
        if parts.scheme or parts.netloc or not parts.path:
            return value
        target = (self.source.parent / unquote(parts.path)).resolve()
        if not target.is_file():
            raise ValueError(f"Missing linked file: {target}")
        relative = Path(os.path.relpath(target, self.destination.parent)).as_posix()
        return urlunsplit(("", "", quote(relative, safe="/"), parts.query, parts.fragment))

    def handle_starttag(self, tag, attributes):
        if tag in ("style", "script"):
            if dict(attributes).get("src"):
                raise ValueError("External scripts are not supported")
            self.capture = tag
            (self.styles if tag == "style" else self.scripts).append("")
            return
        if tag == "body":
            self.in_body = True
            return
        if not self.in_body or self.capture:
            return
        rewritten = []
        for name, value in attributes:
            if name == "id":
                value = self.prefix + value
                if value in self.ids:
                    raise ValueError(f"Duplicate ID: {value}")
                self.ids.add(value)
            elif name == "href":
                value = self.rewrite_link(value)
            elif name in ("aria-labelledby", "aria-describedby", "headers", "for") and value:
                value = " ".join(self.prefix + reference for reference in value.split())
            rewritten.append((name, value))
        if tag == "main":
            tag = "div"
            rewritten = [(name, value) for name, value in rewritten if name != "class"] + [
                ("class", (dict(attributes).get("class", "") + " report-content").strip())]
        rendered = "".join(" " + name if value is None else f' {name}="{escape(value, quote=True)}"'
                           for name, value in rewritten)
        self.body.append(f"<{tag}{rendered}>")

    def handle_endtag(self, tag):
        if tag == self.capture:
            self.capture = None
            return
        if tag == "body":
            self.in_body = False
            return
        if self.in_body and not self.capture:
            self.body.append(f'</{"div" if tag == "main" else tag}>')

    def handle_data(self, data):
        if self.capture:
            (self.styles if self.capture == "style" else self.scripts)[-1] += data
        elif self.in_body:
            self.body.append(data)

    def handle_entityref(self, name):
        self.handle_data(f"&{name};")

    def handle_charref(self, name):
        self.handle_data(f"&#{name};")


def combine(core_path, or_path, destination):
    parts = []
    for source, prefix in ((core_path, ""), (or_path, "or-")):
        report = ReportParts(source, destination, prefix)
        report.feed(source.read_text(encoding="utf-8"))
        report.close()
        if not report.body:
            raise ValueError(f"No report body: {source}")
        parts.append(report)
    core, merged = parts
    if core.styles != merged.styles or core.scripts != merged.scripts:
        raise ValueError("Source report styles or scripts differ; review before combining")
    if core.ids & merged.ids:
        raise ValueError("Conflicting report IDs")
    style = "\n".join(core.styles)
    script = "\n".join(core.scripts)
    html = f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SCN_CORE_CCD | Core 与 OR 合并分析</title><style>{style}
main.combined{{max-width:none;padding:0}}.report-content,.report-nav{{max-width:1440px;margin:auto;padding:22px 32px}}
.report-nav{{display:flex;flex-wrap:wrap;gap:8px 24px;border-bottom:1px solid var(--line)}}
@media(max-width:760px){{.report-content,.report-nav{{padding:16px}}}}
</style></head><body>
<nav class="report-nav" aria-label="报告导航"><a href="#core-report">Core PASS / FAIL</a><a href="#sequence">11 步顺序 yield</a>
<a href="#yield">逐项 yield</a><a href="#core82">原始 82 位读值</a><a href="#wide">完整 120 位读值</a>
<a href="#or-report">OR 合并 PASS / FAIL</a><a href="#or-core82">OR 与原始对照</a><a href="#or-coverage">OR 配对与缺测</a></nav>
<main class="combined"><section id="core-report">{"".join(core.body)}</section>
<section id="or-report">{"".join(merged.body)}</section></main>
<script>{script}</script></body></html>'''
    destination.write_text(html, encoding="utf-8")
    print(f"Combined report: {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Combine the Core and OR reports with distinct anchors")
    parser.add_argument("core", type=Path)
    parser.add_argument("merged", type=Path)
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    combine(arguments.core.resolve(), arguments.merged.resolve(), arguments.output.resolve())