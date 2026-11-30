"""Create fictional English-filled copies of the supplied blank NII form.

Run: uv run python -m scripts.generate_english_forms
Outputs are written under data/phase_1/synthetic; selected sample files are tracked.
"""

import io
import json
import os
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from kpmg.form_extraction.fields import OUTPUT_TEMPLATE, normalize_output


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/phase_1/test/283_raw.pdf"
DESTINATION = ROOT / "data/phase_1/synthetic"
PAGE_WIDTH, PAGE_HEIGHT = 612, 792
IMAGE_WIDTH, IMAGE_HEIGHT = 1082, 1400
INK = (0.08, 0.22, 0.43)


EXAMPLES = [
    {
        "name": "english_full",
        "values": {
            "lastName": "SAMPLE", "firstName": "ALICE", "idNumber": "123456782",
            "gender": "נקבה", "dateOfBirth": {"day": "07", "month": "09", "year": "1991"},
            "address": {"street": "OAK STREET", "houseNumber": "12", "entrance": "A",
                        "apartment": "4", "city": "TESTVILLE", "postalCode": "1234567"},
            "landlinePhone": "031234567", "mobilePhone": "0501234567",
            "jobType": "WAREHOUSE WORKER",
            "dateOfInjury": {"day": "14", "month": "04", "year": "2025"},
            "timeOfInjury": "09:30", "accidentLocation": "במפעל",
            "accidentAddress": "12 OAK STREET, TESTVILLE",
            "accidentDescription": "SLIPPED ON A WET FLOOR WHILE CARRYING A BOX",
            "injuredBodyPart": "LEFT WRIST", "signature": "present",
            "formFillingDate": {"day": "15", "month": "04", "year": "2025"},
            "formReceiptDateAtClinic": {"day": "16", "month": "04", "year": "2025"},
            "medicalInstitutionFields": {"healthFundMember": "מכבי"},
        },
        "applicant": "ALICE SAMPLE", "signature_text": "A. Sample",
        "gender_box": (814, 506), "location_box": (858, 818), "hmo_box": (559, 1257),
    },
    {
        "name": "english_sparse",
        "values": {
            "lastName": "DEMO", "firstName": "BEN", "idNumber": "234567899",
            "gender": "זכר", "dateOfBirth": {"day": "23", "month": "02", "year": "1984"},
            "address": {"street": "PINE ROAD", "houseNumber": "7", "city": "MOCKTON"},
            "jobType": "OFFICE CLERK",
            "dateOfInjury": {"day": "01", "month": "11", "year": "2025"},
            "timeOfInjury": "14:15", "accidentLocation": "ת. דרכים בדרך לעבודה/מהעבודה",
            "accidentAddress": "7 PINE ROAD, MOCKTON",
            "accidentDescription": "TRIPPED ON A CURB ON THE WAY TO WORK",
            "injuredBodyPart": "RIGHT ANKLE",
            "formFillingDate": {"day": "02", "month": "11", "year": "2025"},
        },
        "applicant": "BEN DEMO", "signature_text": "",
        "gender_box": (900, 506), "location_box": (635, 818), "hmo_box": None,
    },
]


def _x(pixel: float) -> float:
    return pixel * PAGE_WIDTH / IMAGE_WIDTH


def _y(pixel: float) -> float:
    return PAGE_HEIGHT - pixel * PAGE_HEIGHT / IMAGE_HEIGHT


def _write(page: canvas.Canvas, x: float, y: float, value: str, size: int = 10) -> None:
    page.setFont("Helvetica", size)
    page.drawString(_x(x), _y(y), value)


def _cells(page: canvas.Canvas, positions: list[int], y: int, digits: str) -> None:
    for x, digit in zip(positions, digits, strict=True):
        page.setFont("Helvetica", 9)
        page.drawCentredString(_x(x), _y(y), digit)


def _date(page: canvas.Canvas, positions: list[int], y: int, value: dict) -> None:
    digits = value["day"] + value["month"] + value["year"]
    _cells(page, positions, y, digits)


def _tick(page: canvas.Canvas, point: tuple[int, int] | None) -> None:
    if point is None:
        return
    x, y = point
    page.setLineWidth(1.5)
    page.line(_x(x - 5), _y(y - 5), _x(x + 5), _y(y + 5))
    page.line(_x(x - 5), _y(y + 5), _x(x + 5), _y(y - 5))


def _overlay(example: dict) -> bytes:
    stream = io.BytesIO()
    page = canvas.Canvas(stream, pagesize=(PAGE_WIDTH, PAGE_HEIGHT))
    page.setFillColorRGB(*INK)
    page.setStrokeColorRGB(*INK)
    values = example["values"]

    _write(page, 88, 35, "SYNTHETIC ENGLISH TEST FORM", 8)
    _date(page, [118, 145, 174, 200, 228, 255, 282, 310], 172, values["formFillingDate"])
    if values.get("formReceiptDateAtClinic"):
        _date(page, [379, 405, 434, 461, 489, 517, 546, 574], 172,
              values["formReceiptDateAtClinic"])
    _date(page, [445, 471, 498, 524, 551, 577, 603, 626], 312, values["dateOfInjury"])

    _write(page, 742, 433, values["lastName"], 11)
    _write(page, 460, 433, values["firstName"], 11)
    _cells(page, [132, 162, 192, 222, 252, 282, 312, 342, 372], 447, values["idNumber"])
    _date(page, [309, 336, 363, 389, 416, 442, 469, 494], 505, values["dateOfBirth"])
    _tick(page, example["gender_box"])

    address = values["address"]
    for key, x in (("street", 730), ("houseNumber", 625), ("entrance", 545),
                   ("apartment", 445), ("city", 203), ("postalCode", 90)):
        if address.get(key):
            _write(page, x, 616, address[key], 9)
    if values.get("landlinePhone"):
        _cells(page, [646, 671, 697, 723, 749, 775, 801, 827, 853], 671,
               values["landlinePhone"])
    if values.get("mobilePhone"):
        _cells(page, [189, 215, 241, 267, 293, 319, 345, 371, 397, 423], 671,
               values["mobilePhone"])

    _write(page, 115, 781, values["jobType"], 10)
    _write(page, 564, 781, values["timeOfInjury"], 10)
    _write(page, 780, 781, "/".join((values["dateOfInjury"][part] for part in ("day", "month", "year"))), 10)
    _tick(page, example["location_box"])
    _write(page, 112, 872, values["accidentAddress"], 10)
    _write(page, 112, 939, values["accidentDescription"], 10)
    _write(page, 112, 995, values["injuredBodyPart"], 10)
    _write(page, 715, 1176, example["applicant"], 10)
    if example["signature_text"]:
        _write(page, 125, 1176, example["signature_text"], 11)
    if example["hmo_box"]:
        _tick(page, (936, 1257))
        _tick(page, example["hmo_box"])
    page.save()
    return stream.getvalue()


def generate_all(source: Path = SOURCE, destination: Path = DESTINATION) -> list[tuple[Path, Path]]:
    """Write PDFs and exact JSON references to data/phase_1/synthetic."""
    destination.mkdir(parents=True, exist_ok=True)
    os.chmod(destination, 0o700)
    outputs = []
    for example in EXAMPLES:
        reader = PdfReader(source)
        if len(reader.pages) != 2:
            raise ValueError("Expected the supplied two-page blank form")
        if any(
            abs(float(page.mediabox.width) - PAGE_WIDTH) > 0.5
            or abs(float(page.mediabox.height) - PAGE_HEIGHT) > 0.5
            or int(page.get("/Rotate", 0)) % 360
            for page in reader.pages
        ):
            raise ValueError("Unexpected page size or rotation for the blank form")
        overlay = PdfReader(io.BytesIO(_overlay(example)))
        writer = PdfWriter(clone_from=source)
        writer.pages[0].merge_page(overlay.pages[0])
        pdf_path = destination / f"{example['name']}.pdf"
        reference_path = destination / f"{example['name']}.reference.json"
        with pdf_path.open("wb") as file:
            writer.write(file)
        reference = normalize_output(example["values"], OUTPUT_TEMPLATE)
        reference_path.write_text(json.dumps(reference, ensure_ascii=False, indent=2) + "\n")
        os.chmod(pdf_path, 0o600)
        os.chmod(reference_path, 0o600)
        outputs.append((pdf_path, reference_path))
    return outputs


if __name__ == "__main__":
    for pdf, reference in generate_all():
        print(pdf, reference)
