import csv
from datetime import date
from io import BytesIO, StringIO
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate


MONTHS = ("Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus",
          "September", "Oktober", "November", "Desember")


def calendar_day(value):
    day = date.fromisoformat(value)
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def clock(minute):
    return f"{minute // 60:02}:{minute % 60:02}"


def event_shift(event):
    return "Malam" if event["start"] >= 18 * 60 else event["shift"]


def time_range(record):
    return f"{clock(record['start'])} - {clock(record['end'])} WIB"


def event_place(event, prokers):
    return event["place"] or prokers.get(event["proker_id"], {}).get("place", "")


def event_pj(event, prokers):
    return event["pj"] or prokers.get(event["proker_id"], {}).get("pj", "")


def csv_cell(value):
    if isinstance(value, str) and (value.lstrip()[:1] in {"=", "+", "-", "@"} or value.startswith(("\t", "\r", "\n"))):
        return "'" + value
    return value


def csv_document(columns, rows):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(columns)
    writer.writerows([csv_cell(value) for value in row] for row in rows)
    return BytesIO(stream.getvalue().encode("utf-8-sig"))


def pdf_document(title, subtitle, sections):
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, topMargin=60, bottomMargin=54, title=title, author="AcaraKu KKN")
    styles = getSampleStyleSheet()
    styles["Title"].alignment = 0
    styles["Title"].textColor = HexColor("#173F36")
    styles["Heading2"].textColor = HexColor("#23634F")
    styles["Normal"].leading = 14
    styles.add(ParagraphStyle("Detail", parent=styles["Normal"], spaceAfter=7, textColor=HexColor("#35483F")))

    def paragraph(value, style):
        text = escape(str(value)).replace("\n", "<br/>")
        return Paragraph(text, styles[style])

    def page_frame(canvas, document):
        canvas.setFillColor(HexColor("#23634F"))
        canvas.rect(document.leftMargin, A4[1] - 43, document.width, 2, fill=1, stroke=0)
        canvas.setFont("Helvetica", 9)
        canvas.drawString(document.leftMargin, 30, "AcaraKu KKN | Merak Belantung")
        canvas.drawRightString(A4[0] - document.rightMargin, 30, str(document.page))

    story = [paragraph(title, "Title"), paragraph(subtitle, "Detail")]
    for heading, lines in sections:
        story.append(KeepTogether([paragraph(heading, "Heading2")] + [paragraph(line, "Detail") for line in lines if line]))
    doc.build(story, onFirstPage=page_frame, onLaterPages=page_frame)
    output.seek(0)
    return output


def timeline_document(file_format, events, prokers, blocks):
    by_event = {identifier: block for block in blocks for identifier in block["event_ids"]}
    rows = []
    written = set()
    for event in events:
        block = by_event.get(event["id"])
        if block and any(identifier in written for identifier in block["event_ids"]):
            continue
        members = [item for item in events if item["id"] in block["event_ids"]] if block else [event]
        written.update(item["id"] for item in members)
        rows.append(dict(event,
                         start=block["start"] if block else event["start"],
                         end=block["end"] if block else event["end"],
                         name=" / ".join(item["name"] for item in members),
                         programs=" / ".join(dict.fromkeys(
                             name for item in members if (name := prokers.get(item["proker_id"], {}).get("name")))),
                         place=" / ".join(dict.fromkeys(place for item in members if (place := event_place(item, prokers)))),
                         pj=" / ".join(dict.fromkeys(person for item in members if (person := event_pj(item, prokers)))),
                         details="Jam per sesi tersedia pada rundown masing-masing." if block else event["details"]))
    if file_format == "csv":
        return csv_document(("Tanggal", "Shift", "Mulai WIB", "Selesai WIB", "Kegiatan", "Proker", "Tempat", "PJ", "Keterangan"), (
            (event["day"], event_shift(event), clock(event["start"]), clock(event["end"]), event["name"],
             event["programs"], event["place"], event["pj"], event["details"])
            for event in rows
        ))
    sections = []
    for event in rows:
        meta = " | ".join(filter(None, (event_shift(event), event["programs"], event["place"], event["pj"])))
        sections.append((f"{calendar_day(event['day'])} | {time_range(event)}", (event["name"], meta, event["details"])))
    return pdf_document("Timeline Besar KKN", "Desa Merak Belantung | 10-25 Januari 2027",
                        sections or [("Jadwal kosong", ("Tidak ada kegiatan untuk filter ini.",))])


def rundown_document(file_format, event, slots, prokers):
    if file_format == "csv":
        overview = (event["day"], event["name"], event_place(event, prokers), event_pj(event, prokers))
        rows = [overview + (clock(slot["start"]), clock(slot["end"]), slot["name"], slot["objective"],
                            slot["steps"], slot["supplies"], slot["pj"], slot["backup"])
            for slot in slots
        ]
        return csv_document(("Tanggal", "Kegiatan", "Lokasi", "PJ kegiatan", "Mulai WIB", "Selesai WIB", "Sesi", "Tujuan",
                             "Langkah", "Perlengkapan", "PJ sesi", "Catatan cadangan"), rows or [overview + ("",) * 8])
    labels = {"objective": "Tujuan", "steps": "Langkah-langkah", "supplies": "Perlengkapan",
              "pj": "Penanggung jawab", "backup": "Catatan cadangan"}
    sections = [(event["name"], (event_place(event, prokers), event_pj(event, prokers), event["details"]))]
    sections.extend((f"{time_range(slot)} | {slot['name']}",
                     [f"{label}\n{slot[field]}" for field, label in labels.items() if slot[field]]) for slot in slots)
    if not slots:
        sections.append(("Daftar sesi", ("Rundown belum diisi.",)))
    return pdf_document("Rundown Kegiatan", f"{calendar_day(event['day'])} | {time_range(event)}", sections)
