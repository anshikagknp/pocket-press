import json
from base64 import b64encode
from io import BytesIO
from pathlib import Path
from typing import Literal
from threading import Lock
from time import perf_counter

import pymupdf as fitz
from fastapi import FastAPI, HTTPException, UploadFile, Form
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field, ValidationError

from ai_listing import draft, provider
from fixed_layout import fixed_epub
from pdf_to_epub import FIGURE, build_epub, read_document, split_into_chapters

ROOT = Path(__file__).parent
MAX_PDF = 4_000_000
MAX_TEXT = 240_000
MAX_CHAPTERS = 500
MAX_PARAGRAPHS = 5000
app = FastAPI(title="Pocket Press")
app.mount("/assets", StaticFiles(directory=ROOT / "assets"), name="assets")
pdf_lock = Lock()


class Chapter(BaseModel):
    headings: dict[int, Literal[2, 3]] = Field(default_factory=dict)
    title: str = Field(min_length=1, max_length=200)
    paragraphs: list[str] = Field(min_length=1, max_length=MAX_PARAGRAPHS)


class Book(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    author: str = Field(min_length=1, max_length=100)
    chapters: list[Chapter] = Field(min_length=1, max_length=MAX_CHAPTERS)


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(ROOT / "index.html")


@app.get("/api/features")
def features():
    return {"provider": provider()}


@app.post("/api/extract")
def extract(file: UploadFile, layout: Literal["manuscript", "fixed"] = Form("manuscript"), use_ai: bool = Form(False)):
    start = perf_counter()
    data = file.file.read(MAX_PDF + 1)
    if len(data) > MAX_PDF:
        raise HTTPException(413, "Please choose a PDF under 4 MB.")
    if b"%PDF-" not in data[:1024]:
        raise HTTPException(400, "Please choose a valid PDF file.")
    try:
        with pdf_lock, fitz.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass:
                raise HTTPException(422, "Open and resave the PDF without a password first.")
            if not 1 <= len(pdf) <= 150:
                raise HTTPException(422, "Please choose a PDF of 150 pages or fewer.")
            title = (pdf.metadata or {}).get("title") or Path(file.filename or "Untitled").stem.replace("_", " ")
            pages = len(pdf)
            if layout == "fixed":
                page = pdf[0]
                scale = 700 / max(page.rect.width, page.rect.height)
                preview = page.get_pixmap(matrix=fitz.Matrix(scale, scale), annots=False)
                indices = sorted(set(range(min(pages, 5))) | {i*(pages-1)//14 for i in range(15)})
                excerpt = "\n".join(pdf[i].get_text(sort=True)[:5000] for i in indices)
                preview_data = b64encode(preview.tobytes("jpeg")).decode()
            else:
                figures = []
                colors = {}
                blocks = list(read_document(pdf, figures, colors))
    except (fitz.FileDataError, ValueError, RuntimeError) as error:
        raise HTTPException(422, "This PDF could not be read. Try resaving it.") from error
    # Release the PDF lock before calling an external service.
    if layout == "fixed":
        return dict(listing=draft(title, excerpt, use_ai), title=title[:160], pages=pages,
                    preview=preview_data, seconds=round(perf_counter() - start, 3))
    if not any(size for _, _, size in blocks):
        raise HTTPException(422, "This PDF has no selectable text. Choose Fixed layout to keep the page images, or run OCR first.")
    if sum(len(text) for _, text, _ in blocks) > MAX_TEXT:
        raise HTTPException(422, "This PDF contains too much text for this version. Try a shorter PDF.")
    pages_with_text = {page for page, _, _ in blocks}
    warnings = []
    if figures:
        warnings.append(f"Figures detected: {len(figures)}. Keep each [[Figure …]] marker on its own line to include the picture in your manuscript.")
    if len(pages_with_text) < pages:
        warnings.append("Some pages had no readable content or were print index pages. Check the chapter list before export.")
    chapters = split_into_chapters(blocks)
    if len(chapters) > MAX_CHAPTERS or any(len(ch["paragraphs"]) > MAX_PARAGRAPHS for ch in chapters):
        chapters = []
        previous_group = None
        for page, text, _ in blocks:
            group = (page - 1) // 10
            if group != previous_group or len(chapters[-1]["paragraphs"]) >= MAX_PARAGRAPHS:
                chapters.append({"title": f"Part {len(chapters) + 1}", "paragraphs": []})
                previous_group = group
            chapters[-1]["paragraphs"].append(text)
        warnings.append("The PDF has many sections. We grouped the text into parts. Review their titles before exporting.")
    return {
        "title": title.strip()[:160] or "Untitled",
        "listing": draft(title, "\n".join(text for _, text, _ in blocks), use_ai),
        "chapters": chapters,
        "warnings": warnings,
        "pages": pages,
        "figure_count": len(figures),
        "has_colors": any(colors.values()),
        "seconds": round(perf_counter() - start, 3),
    }


def cover_for(title, author):
    ink, gold, paper = "#352440", "#efbc78", "#fff3de"
    cover = Image.new("RGB", (1600, 2560), ink)
    draw = ImageDraw.Draw(cover)
    draw.rounded_rectangle((72, 72, 1528, 2488), radius=90, outline=gold, width=5)
    draw.rounded_rectangle((99, 99, 1501, 2461), radius=72, outline=gold, width=2)
    for x, y, radius in [(350,515,55),(1170,370,36),(1050,660,23),(474,300,20),(1270,540,18),(800,1940,44)]:
        draw.polygon([(x,y-radius),(x+radius//4,y-radius//4),(x+radius,y),
                      (x+radius//4,y+radius//4),(x,y+radius),(x-radius//4,y+radius//4),
                      (x-radius,y),(x-radius//4,y-radius//4)], fill=gold)
    draw.ellipse((596,245,1004,653), fill=gold)
    draw.ellipse((698,206,1060,568), fill=ink)
    for side in (-1,1):
        for i in range(3):
            y=737+i*29
            draw.arc((800+side*157-175,y,800+side*157+175,y+204),205,335,fill=paper,width=7)
        draw.line((800+side*85,1940,800+side*435,1940),fill=gold,width=4)
    font_path = str(ROOT / "assets" / "Lato-Regular.ttf")
    for size in range(190, 23, -4):
        font = ImageFont.truetype(font_path, size)
        lines = [""]
        for word in title.split():
            if size == 26 and len(word)>40:
                lines.extend(word[i:i+40] for i in range(0,len(word),40))
                continue
            candidate = (lines[-1] + " " + word).strip()
            if lines[-1] and draw.textlength(candidate, font=font) > 1180:
                lines.append(word)
            else:
                lines[-1] = candidate
        if len(lines)*size*1.15 <= 860 and all(draw.textlength(line, font=font) <= 1180 for line in lines):
            break
    line_height = size * 1.15
    for index, line in enumerate(lines):
        draw.text((800, 1375 + (index - (len(lines) - 1) / 2) * line_height), line, fill=paper, stroke_width=max(1, size // 50),
                  font=font, anchor="mm")
    for size in range(72, 11, -2):
        font = ImageFont.truetype(font_path, size)
        if draw.textlength(author, font=font) <= 1180:
            break
    draw.text((800, 2135), author, fill=gold, font=font, anchor="mm")
    data = BytesIO()
    cover.save(data, "JPEG", quality=88, optimize=True)
    return data.getvalue()


@app.post("/api/export")
def export(book: Book):
    return package(book)


@app.post("/api/illustrated")
def illustrated(file: UploadFile, manuscript: str = Form()):
    start = perf_counter()
    try:
        book = Book.model_validate_json(manuscript)
    except ValidationError as error:
        raise HTTPException(422, "Check the title, author and chapter lengths before exporting.") from error
    data = file.file.read(MAX_PDF + 1)
    if len(data) > MAX_PDF:
        raise HTTPException(413, "Please choose a PDF under 4 MB.")
    images = {}
    required = {int(match[1]) for chapter in book.chapters for text in chapter.paragraphs
                if (match := FIGURE.fullmatch(text.strip()))}
    try:
        document = fitz.open(stream=data, filetype="pdf")
    except (fitz.FileDataError, ValueError, RuntimeError) as error:
        raise HTTPException(422, "Please reselect your original PDF.") from error
    with pdf_lock, document as pdf:
        if pdf.needs_pass or len(pdf) > 150:
            raise HTTPException(422, "Choose an unlocked PDF with up to 150 pages.")
        figures = []
        # Rebuild from the source so no image files or user sessions need storage.
        colors = {}
        list(read_document(pdf, figures, colors))
        if not required.issubset(range(1, len(figures) + 1)):
            raise HTTPException(422, "A figure number is missing from the source. Check your figure markers.")
        total = 0
        for number in sorted(required):
            page, coordinates = figures[number - 1]
            rect = fitz.Rect(coordinates)
            scale = min(3, 1600 / max(rect.width, rect.height))
            pix = pdf[page].get_pixmap(matrix=fitz.Matrix(scale, scale), clip=rect, annots=False)
            images[number] = pix.tobytes("jpeg", jpg_quality=90)
            total += len(images[number])
            if total > 32000000:
                raise HTTPException(413, "The illustrations exceed 32 MB. Split the book into smaller parts.")
    result = package(book, images, colors)
    result["seconds"] = round(perf_counter() - start, 3)
    payload = json.dumps(result).encode()
    chunks = (payload[i:i + 65536] for i in range(0, len(payload), 65536))
    return StreamingResponse(chunks, media_type="application/json")


def package(book, images=None, colors=None):
    start = perf_counter()
    title, author = book.title.strip(), book.author.strip()
    if not title or not author:
        raise HTTPException(422, "Enter a book title and author.")
    chapters = []
    text_length = 0
    for chapter in book.chapters:
        paragraphs = []
        headings = {}
        for index, paragraph in enumerate(chapter.paragraphs):
            if paragraph.strip():
                if index in chapter.headings:
                    headings[len(paragraphs)] = chapter.headings[index]
                paragraphs.append(paragraph.strip())
        if not chapter.title.strip() or not paragraphs:
            raise HTTPException(422, "Each chapter needs a title and some text.")
        text_length += sum(map(len, paragraphs))
        chapters.append({"title": chapter.title.strip(), "paragraphs": paragraphs, "headings": headings})
    if text_length > MAX_TEXT:
        raise HTTPException(422, "This manuscript is too long for this version.")
    cover = cover_for(title, author)
    epub = BytesIO()
    build_epub(chapters, title, author, epub, cover=cover, images=images, colors=colors)
    return {
        "epub": b64encode(epub.getvalue()).decode("ascii"),
        "cover": b64encode(cover).decode("ascii"),
        "seconds": round(perf_counter() - start, 3),
    }


@app.get("/api/sample/{kind}")
def sample(kind: str):
    if kind in ("manuscript", "fixed"):
        text = [
            ("The Night Library", "Mina heard the return cart squeak after the library had closed. "
             "She followed it past the atlas shelf, where a thumb-sized moth was wrestling a red ribbon."),
            ("A Ribbon in the Dark", "The moth introduced himself as Pip. He was returning forgotten "
             "bookmarks before dawn. Mina recognized the ribbon. Her brother had used it in every story "
             "he ever borrowed. She slipped it into her pocket, then stopped. Pip was waiting."),
            ("The Lost-and-Found Shelf", "Mina set out a shoebox and a sign. Before opening time, "
             "she wrote a note to her brother. The ribbon fit neatly inside the envelope. "
             "By the time she looked up, Pip was asleep between two very large dictionaries."),
        ]
    else:
        raise HTTPException(404, "This sample does not exist.")
    with pdf_lock, fitz.open() as pdf:
        for title, body in text:
            page = pdf.new_page()
            if kind == "fixed":
                page.draw_rect(page.rect, fill=(1, .96, .89), color=None)
                page.draw_circle((295, 450), 110, fill=(.27, .19, .37), color=None)
                page.draw_circle((295, 450), 65, fill=(1, .82, .48), color=None)
                page.draw_circle((321, 435), 58, fill=(.27, .19, .37), color=None)
            page.insert_text((60, 80), title, fontsize=24, color=(.58,.16,.25))
            page.insert_textbox(fitz.Rect(60, 115, 525, 600), body, fontsize=13)
        pdf.set_metadata({"title": "The Night Library"})
        return Response(pdf.tobytes(), media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="night-library-{kind}.pdf"'
        })

@app.post("/api/fixed")
def fixed(file: UploadFile, title: str = Form(max_length=160), author: str = Form(max_length=100)):
    start = perf_counter()
    title, author = title.strip(), author.strip()
    if not title or not author:
        raise HTTPException(422, "Enter a book title and author.")
    data = file.file.read(MAX_PDF + 1)
    if len(data) > MAX_PDF:
        raise HTTPException(413, "Please choose a PDF under 4 MB.")
    cover = cover_for(title, author)
    try:
        with pdf_lock, fitz.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass or not 1 <= len(pdf) <= 150:
                raise HTTPException(422, "Choose an unlocked PDF with 1 to 150 pages.")
            result = fixed_epub(pdf, title, author, cover)
    except OverflowError as error:
        raise HTTPException(413, str(error)) from error
    except (fitz.FileDataError, ValueError, RuntimeError) as error:
        raise HTTPException(422, "Could not render this PDF. Try resaving it.") from error

    def chunks():
        yield b'{"epub":"'
        for i in range(0, len(result), 49152):
            yield b64encode(result[i:i+49152])
        yield b'","cover":"' + b64encode(cover) + b'","seconds":' + str(seconds).encode() + b'}'

    seconds = round(perf_counter() - start, 3)
    return StreamingResponse(chunks(), media_type="application/json")
