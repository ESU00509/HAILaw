"""Read local course sources. Never launch Office or follow external relationships."""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
from functools import lru_cache
from threading import Lock
import re
import struct
from defusedxml.ElementTree import fromstring
import olefile
from pypdf import PdfReader

LIMIT = 32 * 1024 * 1024
MAX_PAGES = 800
OCR_LIMIT = 35
ocr_lock = Lock()


@lru_cache(1)
def engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def recognize(image):
    if image.width * image.height > 22000000:
        raise ValueError("图片过大，请降低分辨率")
    image.thumbnail((1800, 2200))
    with ocr_lock:
        import numpy as np

        rows, _ = engine()(np.asarray(image.convert("RGB"))[:, :, ::-1].copy())
    return "\n".join(row[1] for row in rows or [] if float(row[2]) >= 0.5)


def scan_pdf(stream, i):
    import pypdfium2 as pdfium

    # PDFium calls must not overlap, even when reading different files.
    with pdf_lock:
        if not stream:
            raise ValueError("扫描件读取失败")
        doc = pdfium.PdfDocument(stream)
        try:
            page = doc[i]
            scale = min(2.3, 1900 / max(page.get_size()))
            bitmap = page.render(scale=scale)
            image = bitmap.to_pil().copy()
        finally:
            doc.close()
    return recognize(image)


pdf_lock = Lock()


def office(raw, ext):
    with ZipFile(BytesIO(raw)) as z:
        infos = z.infolist()
        if len(infos) > 12000 or sum(x.file_size for x in infos) > 240 * 1024**2:
            raise ValueError("Office 解压量过大，请拆分课件")
        if ext == ".docx":
            root = fromstring(z.read("word/document.xml"))
            parts = []
            for p in root.findall(".//{*}p"):
                text = "".join(t.text or "" for t in p.findall(".//{*}t")).strip()
                if text:
                    parts.append(text)
            yield from sections("\n".join(parts))
            return
        slides = [
            n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)
        ]
        slides.sort(key=lambda n: int(re.search(r"(\d+)\.xml", n)[1]))
        if "ppt/presentation.xml" in z.namelist():
            rels = fromstring(z.read("ppt/_rels/presentation.xml.rels"))
            mapping = {
                r.get("Id"): "ppt/slides/" + Path(r.get("Target", "")).name
                for r in rels
            }
            ids = fromstring(z.read("ppt/presentation.xml")).findall(".//{*}sldId")
            order = [
                mapping.get(
                    next((v for k, v in s.attrib.items() if k.endswith("}id")), "")
                )
                for s in ids
            ]
            if order and all(n in slides for n in order):
                slides = order
        scans = 0
        for i, n in enumerate(slides, 1):
            xml = fromstring(z.read(n))
            paragraphs = [
                "".join(t.text or "" for t in p.findall(".//{*}t"))
                for p in xml.findall(".//{*}p")
            ]
            text = "\n".join(paragraphs)
            scanned = False
            links = "ppt/slides/_rels/" + Path(n).name + ".rels"
            if len(text.strip()) < 18 and links in z.namelist():
                from PIL import Image, UnidentifiedImageError

                for rel in fromstring(z.read(links)):
                    if (
                        not rel.get("Type", "").endswith("/image")
                        or rel.get("TargetMode") == "External"
                    ):
                        continue
                    name = "ppt/media/" + Path(rel.get("Target", "")).name
                    if name not in z.namelist() or not name.lower().endswith(
                        (".jpg", ".png", ".jpeg")
                    ):
                        continue
                    try:
                        with Image.open(BytesIO(z.read(name))) as image:
                            if min(image.size) < 200:
                                continue
                            scans += 1
                            if scans > OCR_LIMIT:
                                raise ValueError(
                                    "一份 PPTX 最多 OCR 35 张图片，请分开上传"
                                )
                            text += "\n" + recognize(image)
                            scanned = True
                    except UnidentifiedImageError:
                        continue
            yield f"幻灯片 {i}", text, scanned


def sections(text):
    for i, start in enumerate(range(0, len(text), 1100), 1):
        yield f"段落组 {i}", text[start : start + 1100], False


def old_slides(raw):
    # Native binary PowerPoint records. A text group need not equal one visible slide.
    with olefile.OleFileIO(BytesIO(raw)) as ole:
        buf = ole.openstream("PowerPoint Document").read()

    def records(start, end, depth=0):
        while start + 8 <= end:
            flags, kind, length = struct.unpack_from("<HHI", buf, start)
            start += 8
            if start + length > end:
                break
            if kind in (4000, 4008):
                yield buf[start : start + length].decode(
                    "utf-16le" if kind == 4000 else "latin1", errors="ignore"
                )
            elif flags & 15 == 15 and depth < 24:
                yield from records(start, start + length, depth + 1)
            start += length

    yield from sections("\n".join(dict.fromkeys(records(0, len(buf)))))


def read_pages(raw, ext):
    if ext == ".pdf":
        pdf = PdfReader(BytesIO(raw))
        if pdf.is_encrypted and not pdf.decrypt(""):
            raise ValueError("请先解除 PDF 的打开密码")
        if len(pdf.pages) > MAX_PAGES:
            raise ValueError("最多 800 页，请拆分教材")
        scans = 0
        for i, p in enumerate(pdf.pages):
            text = p.extract_text() or ""
            scanned = False
            if (
                len(text.strip()) < 8
                and p.get("/Resources")
                and "/XObject" in p["/Resources"]
            ):
                scans += 1
                if scans > OCR_LIMIT:
                    raise ValueError("单份扫描件最多识别 35 页，请拆分后上传")
                text = scan_pdf(raw, i) or text
                scanned = True
            yield f"第 {i + 1} 页", text, scanned
    elif ext in (".docx", ".pptx"):
        yield from office(raw, ext)
    elif ext == ".ppt":
        yield from old_slides(raw)
    elif ext in (".jpg", ".jpeg", ".png"):
        from PIL import Image

        with Image.open(BytesIO(raw)) as img:
            yield "图片 1", recognize(img), True
    elif ext in (".md", ".txt"):
        yield from sections(raw.decode("utf-8-sig"))
    else:
        raise ValueError("请上传 PDF、PPT/PPTX、DOCX、PNG/JPG 或 UTF-8 文本")


def parse(raw, name):
    if not raw or len(raw) > LIMIT:
        raise ValueError("文件为空或超过 32 MB")
    pages = []
    skipped = []
    chars = 0
    for i, (label, body, ocr) in enumerate(read_pages(raw, Path(name).suffix.lower())):
        body = re.sub(r"[ \t]+", " ", body.replace("\x00", "")).strip()
        chars += len(body)
        if chars > 1500000 or i >= MAX_PAGES:
            raise ValueError("资料过长，请拆分为每份最多 150 万字、800 页")
        if len(body) < 4:
            skipped.append(label)
        else:
            pages.append(dict(label=label, text=body, ocr=ocr))
    if not pages:
        raise ValueError(
            "没有识别到正文。图片型课件请导出 PDF 后上传，旧 PPT 可另存为 PPTX。"
        )
    return pages, skipped
