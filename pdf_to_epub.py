import sys
import os
import re
from collections import Counter
from html import escape

import pymupdf as fitz
from ebooklib import epub  # builds EPUB files


def read_blocks(pdf_path):
    """Read the PDF and return a list of text blocks: (page_number, text, font_size)."""
    with fitz.open(pdf_path) as doc:
        return list(read_document(doc))


FIGURE = re.compile(r"\[\[Figure (\d+)\]\]")
CAPTION = re.compile(r"^Fig(?:ure)?[. ]", re.I)


def margin_key(page, rect, text):
    if rect.y1 < page.rect.height * .09 or rect.y0 > page.rect.height * .91:
        if UNIT.match(text) or SECTION.match(text) or re.match(r"^chapter\b", text, re.I):
            return None
        return re.sub(r"\d+", "#", text.casefold())
    return None


def accent(rgb):
    channels = (rgb >> 16, (rgb >> 8) & 255, rgb & 255)
    # Keep ordinary body text theme-aware and avoid pale text on white.
    return max(channels) - min(channels) > 12 and sum(a*b for a,b in zip(channels, (.21,.72,.07))) < 195


def color_runs(text, spans):
    """Map PDF spans onto the cleaned paragraph, accounting for wrapped words."""
    runs = []
    offset = 0
    for span in spans:
        value = span["text"].strip()
        if not value:
            continue
        start = text.find(value, offset)
        if value.endswith("-") and start != offset and text.startswith(value[:-1], offset):
            value = value[:-1]
            start = offset
        if start < 0:
            continue
        offset = start + len(value)
        rgb = span["color"]
        if value and accent(rgb):
            runs.append((start, offset, rgb))
    return runs


def page_lines(page, colors=None, colored_cells=None):
    flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    for block in page.get_text("dict", flags=flags, sort=True)["blocks"]:
        if block["type"] != 0:
            continue
        spans = [span for line in block["lines"] for span in line["spans"]]
        lines = ["".join(span["text"] for span in line["spans"]).strip() for line in block["lines"]]
        text = join_lines([line for line in lines if line]) if any(lines) else ""
        if text:
            if colors is not None:
                runs = color_runs(text, spans)
                if text in colors and colors[text] != runs:
                    colors[text] = []  # Ambiguous repeated text inherits the theme.
                else:
                    colors[text] = runs
                if colored_cells is not None:
                    colored_cells.extend((fitz.Rect(s["bbox"]), s) for s in spans if accent(s["color"]))
            yield fitz.Rect(block["bbox"]), text, round(max(span["size"] for span in spans), 1)


def figure_regions(page, lines):
    regions = []
    for image in page.get_image_info():
        rect = fitz.Rect(image["bbox"]) & page.rect
        if rect.width >= 10 and rect.height >= 10 and rect not in regions:
            regions.append(rect)
    # A caption below vector artwork marks its bottom edge. Keep the labels and
    # paths together, stopping at the preceding heading or body paragraph.
    paths = page.get_drawings()
    for index, (box, text, _) in enumerate(lines):
        if not CAPTION.match(text):
            continue
        top = page.rect.y0
        for prior, label, size in reversed(lines[:index]):
            if size > 12 or (size >= 11 and len(label) > 120) or CAPTION.match(label) or label.startswith("•"):
                top = prior.y1
                break
        if box.y0 - top < 35:
            continue
        drawings = [path["rect"] for path in paths if top <= path["rect"].y0
                    and path["rect"].y1 < box.y0 and path["rect"].height > 4]
        clip = fitz.Rect(0, top, page.rect.width, box.y0)
        labels = [rect for rect, _, _ in lines if rect in clip]
        if not drawings and len(labels) < 4:
            continue
        bounds = fitz.Rect()
        for rect in drawings + labels:
            bounds |= rect
        bounds = (bounds + (-4, -4, 4, 4)) & clip
        if bounds.width > 25 and not any(bounds.intersects(r) for r in regions):
            regions.append(bounds)
    return regions, paths


def table_cell(cell):
    text = (cell or "").strip()
    # Repair tiny word fragments wrapped by narrow columns.
    return re.sub(r"(?<=[a-z])\n(?=[a-z]{1,2}$)", "", text).replace("\n", " ")


def read_document(doc, figures=None, colors=None):
    cells = [[] for _ in doc]
    pages = [list(page_lines(page, colors, cells[page.number])) for page in doc]
    repeats = Counter()
    for page, lines in zip(doc, pages):
        repeats.update({margin_key(page, rect, text) for rect, text, _ in lines})
    for page, lines in zip(doc, pages):
        lines = [(rect, text, size) for rect, text, size in lines
                 if not re.fullmatch(r"(?:page\s*)?\d{1,4}", text, re.I)
                 and not (margin_key(page, rect, text) and repeats[margin_key(page, rect, text)] >= max(3, len(doc) * .3))]
        if sum(bool(re.search(r"(?:\.\s*){5}\d+", text)) for _, text, _ in lines) >= 3:
            continue
        if figures is not None:
            regions, paths = figure_regions(page, lines)
            replacements = []
            for rect in regions:
                figures.append((page.number, tuple(rect)))
                replacements.append((rect, f"[[Figure {len(figures)}]]", 0))
            if len(paths) > 5:
                for table in page.find_tables(paths=paths, use_layout=False).tables:
                    rect = fitz.Rect(table.bbox)
                    if table.row_count < 2 or table.col_count < 2 or any(rect.intersects(r) for r in regions):
                        continue
                    rows = ["\t".join(table_cell(cell) for cell in row)
                            for row in table.extract()]
                    table_text = "\n".join(rows)
                    if colors is not None and cells[page.number]:
                        candidates = [(box, span) for box, span in cells[page.number] if box.intersects(rect)]
                        for r, (row, layout) in enumerate(zip(rows, table.rows)):
                            for c, (value, area) in enumerate(zip(row.split("\t"), layout.cells)):
                                if area and value:
                                    bounds = fitz.Rect(area)
                                    spans = [span for box, span in candidates
                                             if (box & bounds).get_area() > .5 * box.get_area()]
                                    if spans:
                                        colors[(table_text, r, c)] = color_runs(value, spans)
                    replacements.append((rect, table_text, 0))
            lines = [(rect, text, size) for rect, text, size in lines
                     if not any((rect & area).get_area() > .8 * rect.get_area()
                                for area, _, _ in replacements)]
            lines.extend(replacements)
            lines.sort(key=lambda entry: entry[0].y0)
        for _, text, size in lines:
            yield page.number + 1, text, size


def join_lines(lines):
    """Glue the lines of one paragraph together and repair words split with a hyphen."""
    out = lines[0]
    for nxt in lines[1:]:
        if out.endswith("-") and nxt[:1].islower():
            out = out[:-1] + nxt
        else:
            out += " " + nxt
    return out


def find_body_size(blocks):
    """The most common font size (counted by characters) is the normal body text."""
    counts = Counter()
    for _, text, size in blocks:
        if size:
            counts[size] += len(text)
    return counts.most_common(1)[0][0] if counts else 12


UNIT = re.compile(r"^unit\s*[-–—:]?\s*(\d+|[ivxlcdm]+)(?=[\s:–—-]|$)", re.I)
SECTION = re.compile(r"^(\d+(?:\.\d+)+)\.?\s+\S")


def unit_outline(blocks, body):
    candidates = []
    for index, (_, text, size) in enumerate(blocks):
        match = UNIT.match(text)
        if match and size >= body and len(text) <= 200:
            candidates.append((index, match[1].upper(), size))
    if not candidates:
        return []
    # Prefer prominent unit titles over references in the index and running headers.
    largest = max(size for _, _, size in candidates)
    starts = set()
    seen = set()
    for index, number, size in candidates:
        if size >= largest * .9 and number not in seen:
            seen.add(number)
            starts.add(index)
    if len(starts) < 2:
        return []

    chapters = []
    last_unit = max(starts)
    for index, (_, text, size) in enumerate(blocks):
        if index in starts:
            chapters.append(dict(kind="unit", title=text, paragraphs=[], headings={}))
            continue
        if not chapters:
            chapters.append(dict(kind="front", title="Front matter", paragraphs=[], headings={}))
        if (index > last_unit and chapters[-1]["kind"] == "unit" and size >= largest
                and re.match(r"^(appendix|references|bibliography|glossary|index|quick revision|revision sheets|answer key)\b", text, re.I)):
            chapters.append(dict(kind="back", title="Back matter", paragraphs=[], headings={}))
        chapter = chapters[-1]
        number = SECTION.match(text)
        level = None
        if number and size >= body and len(text) <= 200:
            level = min(3, 1 + number[1].count("."))
        elif size >= body * 1.25 and len(text) <= 200:
            level = 2 if size >= largest * .65 else 3
        if level:
            chapter["headings"][len(chapter["paragraphs"])] = level
        chapter["paragraphs"].append(text)
    return chapters


def split_into_chapters(blocks):
    """Prefer unit boundaries before using font size alone."""
    body = find_body_size(blocks)
    outline = unit_outline(blocks, body)
    if outline:
        return outline
    chapters = []  # each: {"title": str, "paragraphs": [str]}
    current = {"title": "Beginning", "paragraphs": []}
    headings_found = 0

    for _, text, size in blocks:
        if size >= body * 1.25 and len(text) < 100:
            headings_found += 1
            if current["paragraphs"]:
                chapters.append(current)
            current = {"title": text, "paragraphs": []}
        else:
            current["paragraphs"].append(text)
    if current["paragraphs"]:
        chapters.append(current)

    # Without usable headings, group the source by page ranges.
    if headings_found < 2 or not chapters:
        chapters, bucket, part = [], [], 1
        for page_number, text, _ in blocks:
            page_part = (page_number - 1) // 10 + 1
            if page_part > part and bucket:
                chapters.append({"title": f"Part {part}", "paragraphs": bucket})
                bucket = []
            part = page_part
            bucket.append(text)
        if bucket:
            chapters.append({"title": f"Part {part}", "paragraphs": bucket})
    return chapters


def build_epub(chapters, title, author, out_path, cover=None, images=None, colors=None):
    colors = colors or {}

    def styled(text, key=None, bullet=False):
        # Match only unchanged content. Never treat manuscript text as markup.
        cursor = len(text) - len(text[1:].lstrip()) if bullet else 0
        result = []
        for start, end, rgb in colors.get(key if key is not None else text, []):
            if end <= cursor:
                continue
            start = max(cursor, start)
            result.append(escape(text[cursor:start]))
            result.append(f'<span class="accent" style="color:#{rgb:06x}">{escape(text[start:end])}</span>')
            cursor = end
        return "".join(result) + escape(text[cursor:])

    book = epub.EpubBook()
    book.set_title(title)
    book.set_language("en")
    book.add_author(author)
    book.add_metadata("OPF", "meta", "reflowable", {"property": "rendition:layout"})
    book.add_metadata("OPF", "meta", "paginated", {"property": "rendition:flow"})
    if cover:
        book.set_cover("cover.jpg", cover)

    images = images or {}
    for number, data in images.items():
        book.add_item(epub.EpubItem(uid=f"figure-{number}", file_name=f"images/{number}.jpg",
                                    media_type="image/jpeg", content=data))
    styles = epub.EpubItem(uid="layout", file_name="book.css", media_type="text/css", content=b"""
        @media (prefers-color-scheme: dark) { .accent { color: inherit !important; } }
        h1, h2, h3 { text-align: left; page-break-after: avoid; hyphens: none; }
        h1 { font-size: 1.6em; } h2 { font-size: 1.35em; } h3 { font-size: 1.15em; }
        p { margin: .45em 0; text-indent: 0; }
        ul { padding-left: 1.4em; } li { margin: .25em 0; }
        figure { margin: 1em 0; text-align: center; page-break-inside: avoid; }
        img { max-width: 100%; max-height: 85vh; height: auto; object-fit: contain; }
        figcaption { font-size: .9em; margin-top: .35em; font-style: italic; }
        table { table-layout: fixed; border-collapse: collapse; width: 100%; margin: 1em 0; font-size: .9em; }
        td, th { border: 1px solid #888; padding: .3em; text-align: left; vertical-align: top; overflow-wrap: anywhere; }
    """)
    book.add_item(styles)
    items = []
    navigation = []
    for i, chapter in enumerate(chapters, start=1):
        item = epub.EpubHtml(title=chapter["title"], file_name=f"chapter_{i}.xhtml", lang="en")
        headings = chapter.get("headings", {})
        item.add_item(styles)
        parts = []
        sections = []
        paragraphs = chapter["paragraphs"]
        skip = set()
        for position, paragraph in enumerate(paragraphs):
            if position in skip:
                continue
            marker = FIGURE.fullmatch(paragraph)
            if marker and int(marker[1]) in images:
                caption = ""
                if position + 1 < len(paragraphs) and CAPTION.match(paragraphs[position + 1]):
                    caption = paragraphs[position + 1]
                    skip.add(position + 1)
                alt = escape(caption or f"Figure {marker[1]}")
                parts.append(f'<figure><img src="images/{marker[1]}.jpg" alt="{alt}"/>')
                if caption:
                    parts.append(f"<figcaption>{styled(caption)}</figcaption>")
                parts.append("</figure>")
                continue
            if "\t" in paragraph and "\n" in paragraph:
                parts.append("<table>")
                for row_index, row in enumerate(paragraph.splitlines()):
                    tag = "th" if row_index == 0 else "td"
                    cells = "".join(f"<{tag}>{styled(cell, (paragraph, row_index, col))}</{tag}>"
                                    for col, cell in enumerate(row.split("\t")))
                    parts.append(f"<tr>{cells}</tr>")
                parts.append("</table>")
                continue
            if paragraph.startswith("•"):
                parts.append("<ul>")
                for idx in range(position, len(paragraphs)):
                    if not paragraphs[idx].startswith("•"):
                        break
                    parts.append(f"<li>{styled(paragraphs[idx], bullet=True)}</li>")
                    skip.add(idx)
                parts.append("</ul>")
                continue
            level = headings.get(position)
            if level in (2, 3):
                anchor = f"section-{position}"
                parts.append(f'<h{level} id="{anchor}">{styled(paragraph)}</h{level}>')
                link = epub.Link(f"{item.file_name}#{anchor}", paragraph, f"s{i}-{position}")
                if level == 2 or not sections:
                    sections.append((link, []))
                else:
                    sections[-1][1].append(link)
            else:
                parts.append(f"<p>{styled(paragraph)}</p>")
        body = "".join(parts)
        item.content = f"<h1>{styled(chapter['title'])}</h1>{body}"
        book.add_item(item)
        items.append(item)
        links = [(link, children) if children else link for link, children in sections]
        navigation.append((item, links) if links else item)

    book.toc = tuple(navigation)  # the clickable table of contents
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["nav"] + items  # the reading order
    epub.write_epub(out_path, book)


def convert(pdf_path, title=None, author="Unknown Author"):
    if not title:
        title = os.path.splitext(os.path.basename(pdf_path))[0].replace("_", " ").title()
    colors = {}
    with fitz.open(pdf_path) as doc:
        blocks = list(read_document(doc, colors=colors))
    if not blocks:
        raise ValueError("No text found. This PDF may be scanned images, which needs OCR.")
    chapters = split_into_chapters(blocks)
    out_path = os.path.splitext(pdf_path)[0] + ".epub"
    build_epub(chapters, title, author, out_path, colors=colors)
    return out_path, len(chapters)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit('Usage: python3 pdf_to_epub.py file.pdf "Title" "Author"')
    pdf = sys.argv[1]
    title = sys.argv[2] if len(sys.argv) > 2 else None
    author = sys.argv[3] if len(sys.argv) > 3 else "Unknown Author"
    path, n = convert(pdf, title, author)
    print(f"Done! Made {path} with {n} chapters.")
