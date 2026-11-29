import io
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from app.services.events import ReviewIssue

PDF_PAGE_SIZE = 50
PDF_ORDER = """
    ORDER BY COALESCE(p.manual_capture_date,substr(p.local_time,1,10)) NULLS LAST,
             CASE WHEN p.manual_capture_date IS NULL THEN p.local_time END NULLS LAST,p.id
"""
REVIEWED_CONTEXT = """
    NOT EXISTS (
        SELECT 1 FROM questions q WHERE q.event_id=p.event_id AND q.status='open'
    )
"""


def _approved_rows(conn, photo_ids, event_id=None, *, reviewed_only=False):
    ids = sorted(set(photo_ids))
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(f"""
        SELECT p.id,p.thumbnail,a.caption,a.approval_token,
               COALESCE(p.manual_capture_date,substr(p.local_time,1,10)) AS capture_date
        FROM pair_approvals a JOIN photos p ON p.id=a.photo_id
        WHERE (? IS NULL OR p.event_id=?) AND p.id IN ({placeholders})
          AND (NOT ? OR {REVIEWED_CONTEXT})
        {PDF_ORDER}
    """, [event_id, event_id, *ids, reviewed_only]).fetchall()
    if len(rows) != len(ids):
        raise ReviewIssue("pairs_require_approval")
    return rows


def selected_pairs(conn, event_id, photo_ids):
    return _approved_rows(conn, photo_ids, event_id)


def reviewed_pdf_page(conn, offset):
    selection = f"""
        FROM pair_approvals a JOIN photos p ON p.id=a.photo_id
        WHERE p.event_id IS NOT NULL AND {REVIEWED_CONTEXT}
    """
    total = conn.execute(f"SELECT COUNT(*) {selection}").fetchone()[0]
    last_offset = max(0, (total - 1) // PDF_PAGE_SIZE * PDF_PAGE_SIZE)
    offset = min(offset // PDF_PAGE_SIZE * PDF_PAGE_SIZE, last_offset)
    rows = conn.execute(f"""
        SELECT p.id AS photo_id,a.approval_token,a.caption,
               COALESCE(p.manual_capture_date,substr(p.local_time,1,10)) AS capture_date
        {selection} {PDF_ORDER}
        LIMIT ? OFFSET ?
    """, (PDF_PAGE_SIZE, offset))
    return {"photos": [dict(row) for row in rows], "offset": offset, "total": total, "limit": PDF_PAGE_SIZE}


def selected_pdf_pairs(conn, selections, *, reviewed_only=False):
    approved = {item.photo_id: item.approval_token for item in selections}
    try:
        rows = _approved_rows(conn, approved, reviewed_only=reviewed_only)
    except ReviewIssue as exc:
        raise ReviewIssue("pdf_approval_changed") from exc
    if len(approved) != len(selections) or any(approved[row["id"]] != row["approval_token"] for row in rows):
        raise ReviewIssue("pdf_approval_changed")
    return rows


def archive(pairs) -> bytes:
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as bundle:
        for position, pair in enumerate(pairs, 1):
            name = f"photo-{position:03}"
            bundle.writestr(f"{name}.jpg", pair["thumbnail"], compress_type=ZIP_STORED)
            bundle.writestr(f"{name}.txt", pair["caption"] + "\n")
    return output.getvalue()
