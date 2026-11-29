def draft(context, names):
    verified = {item["field"]: item["value"] for item in context if item["status"] == "confirmed"}
    place = ", ".join(verified[k] for k in ("place", "city") if k in verified)
    activity = verified.get("activity")
    text = activity or ""
    if place:
        text += (" — " if text else "") + place
    if names:
        text += (" | " if text else "") + " and ".join(names)
    for key in ("occasion", "attendees"):
        if verified.get(key):
            text += (" | " if text else "") + verified[key]
    return text or None
