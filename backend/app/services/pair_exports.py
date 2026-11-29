import io
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from app.services.events import ReviewIssue


def _approved_rows(conn, photo_ids, event_id=None):
    ids = sorted(set(photo_ids))
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(f"""
        SELECT p.id,p.thumbnail,a.caption,a.approval_token,
               COALESCE(p.manual_capture_date,substr(p.local_time,1,10)) AS capture_date
        FROM pair_approvals a JOIN photos p ON p.id=a.photo_id
        WHERE (? IS NULL OR p.event_id=?) AND p.id IN ({placeholders})
        ORDER BY capture_date NULLS LAST,
                 CASE WHEN p.manual_capture_date IS NULL THEN p.local_time END NULLS LAST,p.id
    """, [event_id, event_id, *ids]).fetchall()
    if len(rows) != len(ids):
        raise ReviewIssue("pairs_require_approval")
    return rows


def selected_pairs(conn, event_id, photo_ids):
    return _approved_rows(conn, photo_ids, event_id)


def selected_pdf_pairs(conn, selections):
    approved = {item.photo_id: item.approval_token for item in selections}
    try:
        rows = _approved_rows(conn, approved)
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
