from app.services.events import _distance, _normalised, _observation, _venue


def _suggest(photos, field, radius):
    choices = []
    for photo in photos:
        observation = _observation(photo)
        value = _venue(photo) if field == "place" else (
            observation.get("visible_activity") if not observation.get("activity_is_ambiguous") else None
        )
        if value:
            choices.append((value, photo["id"]))
    if (
        field == "place" and choices
        and any((distance := _distance(a, b)) is not None and distance > radius
                for index, a in enumerate(photos) for b in photos[index + 1:])
    ):
        return None, "Location coordinates differ across these photos."
    if len({_normalised(value) for value, _ in choices}) > 1:
        return None, "Visual clues differ across these photos."
    if not choices:
        return None, None
    value, photo_id = choices[0]
    return {"value": value, "source": "vlm_suggested" if field == "place" else "vlm_observed", "photo_id": photo_id}, None


def questions_for(conn, event_id, photos, context, radius):
    city = next((item["value"] for item in context if item["field"] == "city" and item["status"] == "confirmed"), None)
    result = []
    for row in conn.execute("SELECT id, field, status FROM questions WHERE event_id=? ORDER BY field DESC", (event_id,)):
        if row["field"] == "place":
            prompt = f"Which venue or place in {city} was this?" if city else "Where specifically were you?"
        else:
            prompt = "What were you doing together here?"
        suggestion, conflict = _suggest(photos, row["field"], radius)
        result.append(dict(row) | {"prompt": prompt, "suggestion": suggestion, "conflict": conflict})
    return result
