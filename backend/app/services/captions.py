from datetime import date


def confirmed_names(conn, photo_id):
    return [row[0] for row in conn.execute("""
        SELECT n.display_name FROM person_tags t JOIN people n ON n.slot=t.slot
        WHERE t.photo_id=? AND t.status='confirmed' ORDER BY t.slot
    """, (photo_id,))]


def _details(context):
    verified = {item["field"]: item["value"] for item in context if item["status"] == "confirmed"}
    place = ", ".join(verified[k] for k in ("place", "city") if k in verified)
    return place, verified.get("activity", ""), verified.get("occasion", ""), verified.get("attendees", "")


def _date_label(capture_date):
    if capture_date:
        captured = date.fromisoformat(capture_date)
        return f"{captured.day} {captured:%B %Y}"
    return ""


def draft(context, names, capture_date=None):
    place, activity, occasion, attendees = _details(context)
    event = " — ".join(filter(None, (activity, place)))
    body = " | ".join(filter(None, (event, " and ".join(names), occasion, attendees)))
    return " — ".join(filter(None, (_date_label(capture_date), body))) or None


def wording_options(context, names, capture_date):
    original = draft(context, names, capture_date)
    if not original:
        return []
    place, activity, occasion, attendees = _details(context)
    when = _date_label(capture_date)
    who = " and ".join(names)
    sentence = " at ".join(filter(None, (activity.rstrip("."), place)))
    supplementary = [
        prefix + value.rstrip(".") + "."
        for prefix, value in (("Pictured: ", who), ("Occasion: ", occasion), ("Other attendees: ", attendees))
        if value
    ]
    narrative = " ".join(filter(None, (
        " — ".join(filter(None, (when, sentence))) + "." if sentence else when,
        *supplementary,
    )))
    place_first = " — ".join(filter(None, (when, place, activity)))
    concise = " | ".join(filter(None, (place_first, who, occasion, attendees)))
    labelled = " ".join(filter(None, (
        when + "." if when else "",
        activity.rstrip(".") + "." if activity else "",
        "Location: " + place.rstrip(".") + "." if place else "",
        *supplementary,
    )))
    return list(dict.fromkeys(filter(None, (original, narrative, concise, labelled))))
