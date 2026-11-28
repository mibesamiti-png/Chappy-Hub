from pathlib import Path

try:
    import PySide6

    root = Path(PySide6.__file__).resolve().parent
    print("PySide6 root:", root)

    resources = list(
        root.rglob("qtwebengine_resources*.pak")
    )
    print(
        "WebEngine resources:",
        resources[0].parent
        if resources
        else "NOT FOUND",
    )

    locale_dirs = []
    for pack in root.rglob("ja.pak"):
        if (
            pack.parent.name
            == "qtwebengine_locales"
        ):
            locale_dirs.append(pack.parent)

    print(
        "WebEngine locales:",
        locale_dirs[0]
        if locale_dirs
        else "NOT FOUND",
    )

    processes = list(
        root.rglob("QtWebEngineProcess.exe")
    )
    print(
        "QtWebEngineProcess:",
        processes[0]
        if processes
        else "NOT FOUND",
    )

except Exception as exc:
    print(
        "WebEngine probe error:",
        repr(exc),
    )
