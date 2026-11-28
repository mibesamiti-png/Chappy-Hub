from app.library.project_manager import STATUS_LABELS

def normalize(text):
    return (text or "").strip().lower()


def contains_all(text, query):
    text = normalize(text)
    terms = [x for x in normalize(query).split() if x]
    return all(term in text for term in terms)


def build_search_results(query, chats, projects, memos, people):
    q = normalize(query)
    if not q:
        return []

    results = []

    for i, item in enumerate(chats):
        blob = " ".join([
            item.get("name", ""),
            item.get("url", ""),
            item.get("category", ""),
        ])
        if contains_all(blob, q):
            results.append({
                "type": "chat",
                "title": item.get("name", ""),
                "subtitle": item.get("category", ""),
                "payload": i,
                "search_blob": blob,
            })

    for i, item in enumerate(projects):
        sequence_text = " ".join(
            item.get("prompt_sequence", [])
            if isinstance(item.get("prompt_sequence"), list)
            else []
        )
        related_chat_text = " ".join(
            str(url)
            for url in (
                item.get(
                    "chat_urls",
                    [],
                )
                if isinstance(
                    item.get(
                        "chat_urls",
                        [],
                    ),
                    list,
                )
                else []
            )
        )

        related_chat_title_text = " ".join(
            str(title)
            for title in (
                item.get(
                    "chat_titles",
                    {},
                ).values()
                if isinstance(
                    item.get(
                        "chat_titles",
                        {},
                    ),
                    dict,
                )
                else []
            )
        )

        blob = " ".join([
            item.get("name", ""),
            item.get("status", ""),
            str(item.get("progress", 0)),
            item.get("next_action", ""),
            item.get("chat_url", ""),
            related_chat_text,
            related_chat_title_text,
            item.get("local_path", ""),
            item.get("default_prompt", ""),
            sequence_text,
            item.get("notes", ""),
            " ".join(
                item.get("tags", [])
                if isinstance(item.get("tags"), list)
                else []
            ),
        ])
        if contains_all(blob, q):
            status_key = item.get("status", "Active")
            subtitle = (
                f"{STATUS_LABELS.get(status_key, status_key)} / "
                f"{item.get('progress', 0)}%"
            )
            if item.get("next_action"):
                subtitle += " / 次: " + item.get("next_action", "")[:70]

            results.append({
                "type": "project",
                "title": item.get("name", ""),
                "subtitle": subtitle,
                "payload": i,
                "search_blob": blob,
            })

    for item in memos:
        blob = " ".join([
            item.get("category", ""),
            item.get("text", ""),
            " ".join(
                item.get("tags", [])
                if isinstance(item.get("tags"), list)
                else []
            ),
        ])
        if contains_all(blob, q):
            results.append({
                "type": "memo",
                "title": item.get("text", "")[:60],
                "subtitle": item.get("category", ""),
                "payload": item.get("id"),
                "search_blob": blob,
            })

    for item in people:
        event_blob = []
        for event in item.get("events", []):
            event_blob.extend([
                event.get("date", ""),
                event.get("title", ""),
                event.get("details", ""),
                event.get("impression_change", ""),
            ])

        blob = " ".join([
            item.get("name", ""),
            item.get("relation", ""),
            item.get("likes", ""),
            item.get("dislikes", ""),
            item.get("impression", ""),
            item.get("facts", ""),
            item.get("notes", ""),
            " ".join(
                item.get("tags", [])
                if isinstance(item.get("tags"), list)
                else []
            ),
            " ".join(event_blob),
        ])

        if contains_all(blob, q):
            results.append({
                "type": "person",
                "title": item.get("name", ""),
                "subtitle": item.get("relation", ""),
                "payload": item.get("id"),
                "search_blob": blob,
            })

    return results
