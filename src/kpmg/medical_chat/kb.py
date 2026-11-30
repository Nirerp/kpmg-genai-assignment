"""Turn the supplied service tables into source-addressable records."""

from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
import re


HMOS = {"מכבי": "maccabi", "מאוחדת": "meuhedet", "כללית": "clalit"}
TIERS = {"זהב": "gold", "כסף": "silver", "ארד": "bronze"}


@dataclass(frozen=True)
class KnowledgeRecord:
    source_id: str
    source_file: str
    source_row: int | None
    category: str
    service: str
    hmo: str
    tier: str | None
    benefit: str
    kind: str = "benefit"
    external_url: str = ""

    def embedding_text(self) -> str:
        return (f"קטגוריה: {self.category} | שירות: {self.service} | "
                f"קופה: {self.hmo} | מסלול: {self.tier or 'כל המסלולים'} | "
                f"מידע: {self.benefit}")


class _ServiceParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.rows: list[list[str]] = []
        self.contacts: list[tuple[str, str]] = []
        self._in_title = False
        self._in_table = False
        self._in_cell = False
        self._in_li = False
        self._row: list[str] | None = None
        self._parts: list[str] = []
        self._li_links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "h2":
            self._in_title = True
            self._parts = []
        elif tag == "table":
            self._in_table = True
        elif tag == "tr" and self._in_table:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._in_cell = True
            self._parts = []
        elif tag == "li" and not self._in_table:
            self._in_li = True
            self._parts = []
            self._li_links = []
        elif tag == "br" and (self._in_cell or self._in_li):
            self._parts.append("\n")
        elif tag == "a" and self._in_li:
            self._li_links.extend(value for key, value in attrs
                                  if key == "href" and value)

    def handle_data(self, data: str) -> None:
        if self._in_title or self._in_cell or self._in_li:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "h2" and self._in_title:
            self.title = " ".join("".join(self._parts).split())
            self._in_title = False
        elif tag in ("td", "th") and self._in_cell:
            assert self._row is not None
            self._row.append("\n".join(" ".join(line.split())
                                        for line in "".join(self._parts).splitlines()))
            self._in_cell = False
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None
        elif tag == "table":
            self._in_table = False
        elif tag == "li" and self._in_li:
            content = " ".join("".join(self._parts).split())
            self.contacts.append((content, self._li_links[0] if self._li_links else ""))
            self._in_li = False


def parse_file(path: Path) -> list[KnowledgeRecord]:
    parser = _ServiceParser()
    parser.feed(path.read_text(encoding="utf-8"))
    if not parser.title or len(parser.rows) != 7 or parser.rows[0][1:] != list(HMOS):
        raise ValueError(f"Unexpected medical service table: {path.name}")

    records: list[KnowledgeRecord] = []
    for row_number, cells in enumerate(parser.rows[1:], 1):
        if len(cells) != 4 or not cells[0]:
            raise ValueError(f"Invalid row {row_number} in {path.name}")
        for hmo, cell in zip(HMOS, cells[1:], strict=True):
            benefits: dict[str, str] = {}
            for line in cell.splitlines():
                if not line:
                    continue
                match = re.fullmatch(r"(זהב|כסף|ארד):\s*(.+)", line)
                if not match or match[1] in benefits:
                    raise ValueError(f"Invalid tier in {path.name} row {row_number}")
                benefits[match[1]] = match[2]
            if set(benefits) != set(TIERS):
                raise ValueError(f"Missing tier in {path.name} row {row_number}")
            for tier in TIERS:
                records.append(KnowledgeRecord(
                    source_id=f"{path.stem}:r{row_number}:{HMOS[hmo]}:{TIERS[tier]}",
                    source_file=path.name, source_row=row_number,
                    category=parser.title, service=cells[0], hmo=hmo,
                    tier=tier, benefit=benefits[tier],
                ))

    for hmo in HMOS:
        details = [(text, url) for text, url in parser.contacts
                   if text.startswith(f"{hmo}:")]
        if len(details) != 2:
            raise ValueError(f"Missing contact details for {hmo} in {path.name}")
        records.append(KnowledgeRecord(
            source_id=f"{path.stem}:contact:{HMOS[hmo]}",
            source_file=path.name, source_row=None, category=parser.title,
            service="פרטי קשר", hmo=hmo, tier=None,
            benefit=" | ".join(text for text, _ in details),
            kind="contact", external_url=next((url for _, url in details if url), ""),
        ))
    return records


def load_records(directory: Path) -> list[KnowledgeRecord]:
    paths = sorted(directory.glob("*.html"))
    if not paths:
        raise ValueError(f"No HTML files in {directory}")
    return [record for path in paths for record in parse_file(path)]
