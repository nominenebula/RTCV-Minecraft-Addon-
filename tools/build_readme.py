"""Builds README.html from README.md (run: py tools\\build_readme.py).

Handles what the README uses: headings, paragraphs, lists (one nested level), tables,
quotes, code blocks, **bold**, *italic*, `code` and links. Each ## part becomes a card, and
a "Jump to a part" list is made from them. The look lives in tools/readme.css.
"""
import html
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HOLD = "\u0001"       # marks a set-aside code span while the rest of a line is formatted


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"[*`]", "", text).lower()).strip("-")


def inline(text):
    """Inline code is set aside first, so **bold** can wrap it, then put back at the end."""
    codes = []

    def keep(m):
        codes.append("<code>" + html.escape(m.group(1)) + "</code>")
        return f"{HOLD}{len(codes) - 1}{HOLD}"

    p = html.escape(re.sub(r"`([^`]+)`", keep, text), quote=False)
    p = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', p)
    p = re.sub(r"(?<![\"'>=])(https?://[^\s<)*]+[^\s<).,*])", r'<a href="\1">\1</a>', p)
    p = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", p)
    p = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", p)
    return re.sub(HOLD + r"(\d+)" + HOLD, lambda m: codes[int(m.group(1))], p)


LIST_ITEM = re.compile(r"^(\s*)(-|\d+\.)\s+(.*)$")


def render_list(lines):
    out, stack = [], []          # stack of (indent, tag)
    for line in lines:
        m = LIST_ITEM.match(line)
        if not m:                 # a continuation line
            out[-1] = out[-1][:-5] + " " + inline(line.strip()) + "</li>"
            continue
        indent, marker, text = len(m.group(1)), m.group(2), m.group(3)
        tag = "ol" if marker[0].isdigit() else "ul"
        while stack and indent < stack[-1][0]:
            out.append(f"</{stack.pop()[1]}></li>")
        if not stack or indent > stack[-1][0]:
            if stack:
                out[-1] = out[-1][:-5]          # open the nested list inside the last item
            out.append(f"<{tag}>")
            stack.append((indent, tag))
        out.append(f"<li>{inline(text)}</li>")
    while stack:
        tag = stack.pop()[1]
        out.append(f"</{tag}>" + ("</li>" if stack else ""))
    return "\n".join(out)


def render_table(lines):
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in lines]
    head, body = rows[0], [r for r in rows[1:] if not all(re.fullmatch(r":?-+:?", c) for c in r)]
    out = ["<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr></thead><tbody>"]
    out += ["<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in body]
    return "\n".join(out + ["</tbody></table>"])


def render_blocks(lines):
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.strip() == "---":
            i += 1
        elif line.startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            out.append("<pre><code>" + html.escape("\n".join(lines[i + 1:j])) + "</code></pre>")
            i = j + 1
        elif line.startswith("### "):
            out.append(f'<h3 id="{slug(line[4:])}">{inline(line[4:])}</h3>')
            i += 1
        elif line.startswith("|"):
            j = i
            while j < len(lines) and lines[j].startswith("|"):
                j += 1
            out.append(render_table(lines[i:j]))
            i = j
        elif line.startswith(">"):
            j = i
            while j < len(lines) and lines[j].startswith(">"):
                j += 1
            inner = [l[1:].lstrip() if l[1:2] == " " else l[1:] for l in lines[i:j]]
            out.append("<blockquote>" + render_blocks(inner) + "</blockquote>")
            i = j
        elif LIST_ITEM.match(line):
            j = i
            while j < len(lines) and lines[j].strip() and (LIST_ITEM.match(lines[j]) or lines[j].startswith("   ")):
                j += 1
            out.append(render_list(lines[i:j]))
            i = j
        else:
            j = i
            while (j < len(lines) and lines[j].strip() and not lines[j].startswith(("|", ">", "```", "#"))
                   and not LIST_ITEM.match(lines[j])):
                j += 1
            out.append("<p>" + inline(" ".join(l.strip() for l in lines[i:j])) + "</p>")
            i = j
    return "\n".join(out)


def build():
    lines = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
    title = next(l[2:] for l in lines if l.startswith("# "))
    sections, current = [], ("", [])
    for line in lines:
        if line.startswith("# "):
            continue
        if line.startswith("## "):
            sections.append(current)
            current = (line[3:], [])
        else:
            current[1].append(line)
    sections.append(current)
    toc = "\n".join(f'<li><a href="#{slug(h)}">{inline(h)}</a></li>' for h, _ in sections if h)
    cards = []
    for heading, body in sections:
        if not heading:
            cards.append(f'<div class="card" id="top"><h1>{inline(title)}</h1>\n{render_blocks(body)}</div>')
        else:
            cards.append(f'<div class="card" id="{slug(heading)}"><a class="top" href="#top">back to top</a>'
                         f'<h2>{inline(heading)}</h2>\n{render_blocks(body)}</div>')
    css = (HERE / "readme.css").read_text(encoding="utf-8")
    page = (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>{html.escape(title)} - Read Me</title><style>\n{css}</style></head>\n'
            f'<body><div class="wrap">\n{cards[0]}\n'
            f'<nav class="toc"><div class="toctitle">Jump to a part</div>\n<ul>\n{toc}\n</ul></nav>\n'
            + "\n".join(cards[1:]) + "\n</div></body></html>\n")
    (ROOT / "README.html").write_text(page, encoding="utf-8")
    return len(sections) - 1


if __name__ == "__main__":
    print(f"README.html written ({build()} parts).")
