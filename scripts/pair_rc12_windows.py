"""Package the approved HTML renders beside the corresponding native Windows captures."""
import argparse
from html import escape
from pathlib import Path
from shutil import copyfile

parser = argparse.ArgumentParser()
parser.add_argument("reference", type=Path)
parser.add_argument("windows", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
screens = sorted(args.windows.glob("[0-9][0-9]-*.png"))
if len(screens) != 63:
    raise SystemExit(f"Expected 63 Windows captures, received {len(screens)}")
args.output.mkdir(parents=True, exist_ok=True)
parts = ['<!doctype html><html lang="ru"><meta charset="utf-8"><title>RC12 Rev2</title>',
         '<style>body{background:#191b22;color:#eee;font:16px system-ui;margin:24px}'
         'section{display:grid;grid-template-columns:1fr 1fr;gap:12px}img{width:100%;height:auto}h2{margin-top:36px}</style>',
         '<h1>RC12 Rev2 · 63 сравнения при 100%</h1>']
for index, screen in enumerate(screens, 1):
    number = f"{index:02}"
    if not screen.name.startswith(number + "-"):
        raise SystemExit(f"Unexpected Windows capture: {screen.name}")
    left, right = f"{number}-HTML.png", f"{number}-Windows.png"
    copyfile(args.reference / f"{number}.png", args.output / left)
    copyfile(screen, args.output / right)
    parts.append(f'<h2>{escape(screen.stem)}</h2><section>'
                 f'<div>Макет<a href="{left}"><img loading="lazy" src="{left}" alt="Макет"></a></div>'
                 f'<div>Windows<a href="{right}"><img loading="lazy" src="{right}" alt="Windows"></a></div></section>')
(args.output/"index.html").write_text("\n".join(parts)+"</html>", encoding="utf-8")
