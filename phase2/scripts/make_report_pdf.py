"""Build docs/PayLink_Final_Report.pdf from docs/final-report.md (+ quality analysis and ADR summaries)."""

import pathlib

import markdown
from weasyprint import HTML

root = pathlib.Path(__file__).resolve().parents[1]
parts = ["final-report.md", "quality-analysis.md", "deployment-comparison.md", "change-request-electroco-v2.md"]
md = "\n\n".join((root / "docs" / p).read_text() for p in parts)
body = markdown.markdown(md, extensions=["tables", "fenced_code"])
css = """@page{size:A4;margin:14mm} body{font-family:DejaVu Sans,sans-serif;font-size:9pt;line-height:1.35}
h1{color:#14427a;border-bottom:2px solid #14427a;page-break-before:always} h1:first-of-type{page-break-before:avoid}
h2{color:#14427a} table{border-collapse:collapse;width:100%;font-size:7.8pt;margin:6px 0}
td,th{border:1px solid #999;padding:3px;vertical-align:top} th{background:#e8eef6}
pre{background:#f4f4f4;padding:6px;font-size:7.5pt;white-space:pre-wrap} code{font-size:7.8pt}"""
HTML(string=f"<style>{css}</style>{body}").write_pdf(root / "docs" / "PayLink_Final_Report.pdf")
print("written docs/PayLink_Final_Report.pdf")
