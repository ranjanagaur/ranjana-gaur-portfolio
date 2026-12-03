from pathlib import Path

root = Path(r"C:\Users\Ranjana Gaur\Downloads\final grade XII projects\ranjana-gaur-portfolio")
text = (root / "index.html").read_text(encoding="utf-8")
start = text.index("<style>") + len("<style>\n")
end = text.index("</style>")
(root / "styles.css").write_text(text[start:end], encoding="utf-8")
marker = '      <details class="record" id="record">'
rec_start = text.index(marker)
rec_end = text.index("    </div>\n\n    <div class=\"wrap\">", rec_start)
(root / "_record_fragment.html").write_text(text[rec_start:rec_end], encoding="utf-8")
print("css", end - start)
print("record", rec_end - rec_start)
