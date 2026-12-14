from pathlib import Path

import pymupdf
import pytest
from PIL import Image


@pytest.fixture
def out(tmp_path) -> Path:
    d = tmp_path / "out"
    d.mkdir()
    return d


@pytest.fixture
def image_file(tmp_path) -> Path:
    path = tmp_path / "logo.png"
    img = Image.new("RGB", (400, 200), (30, 90, 200))
    for x in range(0, 400, 7):
        for y in range(0, 200, 5):
            img.putpixel((x, y), (x % 255, y % 255, 120))
    img.save(path)
    return path


@pytest.fixture
def sample_pdf(tmp_path, image_file) -> Path:
    """PDF de 5 pages : texte, un tableau (page 2), une image (page 3), données sensibles (page 4)."""
    doc = pymupdf.open()
    for i in range(1, 6):
        page = doc.new_page()
        page.insert_text((72, 72), f"Page {i} du document de test", fontsize=14)
        page.insert_text((72, 100), "Lorem ipsum PDF Tools Desktop", fontsize=11)
    # Tableau dessiné avec des bordures
    page = doc[1]
    rows = [["Produit", "Quantité", "Prix"], ["Pommes", "3", "2,50"], ["Poires", "10", "4,75"]]
    x0, y0, cw, rh = 72, 150, 120, 24
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            rect = pymupdf.Rect(x0 + c * cw, y0 + r * rh, x0 + (c + 1) * cw, y0 + (r + 1) * rh)
            page.draw_rect(rect, color=(0, 0, 0), width=1)
            page.insert_text((rect.x0 + 4, rect.y1 - 7), value, fontsize=10)
    doc[2].insert_image(pymupdf.Rect(72, 200, 472, 400), filename=str(image_file))
    doc[3].insert_text((72, 200), "Contact : jean.dupont@example.com  tel 06 12 34 56 78", fontsize=11)
    doc[3].insert_text((72, 220), "Code secret : ALPHA-42", fontsize=11)
    doc.set_metadata({"title": "Document de test", "author": "Testeur", "subject": "Tests"})
    path = tmp_path / "sample.pdf"
    doc.save(path)
    return path


def page_texts(path) -> list[str]:
    with pymupdf.open(path) as doc:
        return [p.get_text() for p in doc]
