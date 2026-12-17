from html import escape
from io import BytesIO
from pathlib import Path

import pymupdf as fitz
from ebooklib import epub

ASSETS = Path(__file__).parent / "assets"


def overlay(page, width, height):
    sx, sy = 100 / page.rect.width, 100 / page.rect.height
    for block in page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"]).strip()
            box = fitz.Rect(line["bbox"]) * page.rotation_matrix
            if not text or not box.intersects(page.rect):
                continue
            yield (f'<span style="left:{box.x0*sx:.4f}%;top:{box.y0*sy:.4f}%;'
                   f'width:{box.width*sx:.4f}%;height:{box.height*sy:.4f}%;'
                   f'font-size:min({box.height*sx*.78:.4f}vw,{box.height*sy*.78:.4f}vh)">{escape(text)}</span>')


def fixed_epub(pdf, title, author, cover):
    book = epub.EpubBook()
    book.set_title(title)
    book.set_language("en")
    book.add_author(author)
    book.set_cover("cover.jpg", cover, create_page=False)
    book.add_metadata("OPF", "meta", "pre-paginated", {"property": "rendition:layout"})
    book.add_metadata("OPF", "meta", "paginated", {"property": "rendition:flow"})
    book.add_metadata("OPF", "meta", "none", {"property": "rendition:spread"})
    book.add_metadata("OPF", "meta", None, {"name": "fixed-layout", "content": "true"})
    book.add_item(epub.EpubItem(uid="font", file_name="Lato-Regular.ttf",
                               media_type="font/ttf", content=(ASSETS / "Lato-Regular.ttf").read_bytes()))
    css = epub.EpubItem(uid="css", file_name="page.css", media_type="text/css", content=b"""
        @font-face { font-family: Lato; src: url('Lato-Regular.ttf'); }
        html, body, div, img, span { margin:0; padding:0; border:0; }
        html, body { width:100%; height:100%; overflow:hidden; }
        div { position:relative; overflow:hidden; margin:auto; width:100%; height:100%; }
        img { display:block; width:100%; height:100%; object-fit:contain; }
        span { position:absolute; opacity:0; white-space:pre; font-family:Lato; line-height:1; }
    """ + b"/*\n" + (ASSETS / "OFL.txt").read_bytes() + b"\n*/")
    book.add_item(css)
    pages = []
    total = 0
    for n, page in enumerate(pdf, 1):
        scale = 2000 / max(page.rect.width, page.rect.height)
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), annots=False)
        w, h = pix.width, pix.height
        if n == 1:
            book.add_metadata("OPF", "meta", None, {"name": "original-resolution", "content": f"{w}x{h}"})
        data = pix.tobytes("jpeg", jpg_quality=88)
        total += len(data)
        if total > 64000000:
            raise OverflowError("Page images exceed 64 MB. Split the PDF or choose reflowable.")
        book.add_item(epub.EpubItem(uid=f"img{n}", file_name=f"{n}.jpg", media_type="image/jpeg", content=data))
        item = epub.EpubHtml(title=f"Page {n}", file_name=f"page-{n}.xhtml", lang="en")
        item.metas.append({"name": "viewport", "content": f"width={w},height={h}"})
        item.add_item(css)
        item.content = (f'<div style="max-width:{100*w/h:.5f}vh;max-height:{100*h/w:.5f}vw"><img src="{n}.jpg" alt="Page {n}"/>'
                        + "".join(overlay(page, w, h)) + "</div>")
        book.add_item(item)
        pages.append(item)
    book.spine = pages
    book.toc = pages
    book.add_item(epub.EpubNav())
    book.add_item(epub.EpubNcx())
    out = BytesIO()
    epub.write_epub(out, book)
    return out.getvalue()
