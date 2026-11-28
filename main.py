# Direct launches use the same update lock and recovery as run.bat.
if __name__ == "__main__":
    import hub_launch
    if not hub_launch.launch_active():
        raise SystemExit(hub_launch.main(["launch"]))

import os
import sys
from pathlib import Path


def configure_qt_webengine_paths():
    """
    PySide6 wheelの内部構造はバージョン/OSで変わるため、
    実ファイルを探してQtWebEngineへ渡す。
    必ずQtWebEngine importより前に実行する。
    """
    try:
        import PySide6
    except Exception:
        return

    pyside_dir = Path(PySide6.__file__).resolve().parent

    # 1) WebEngine resources
    resource_dir = None
    for candidate in (
        pyside_dir / "Qt" / "resources",
        pyside_dir / "resources",
        pyside_dir,
    ):
        if not candidate.exists():
            continue

        if (
            (candidate / "qtwebengine_resources.pak").exists()
            or (candidate / "qtwebengine_resources_100p.pak").exists()
            or (candidate / "qtwebengine_resources_200p.pak").exists()
        ):
            resource_dir = candidate
            break

    if resource_dir is None:
        try:
            pak = next(
                pyside_dir.rglob(
                    "qtwebengine_resources*.pak"
                ),
                None,
            )
            if pak is not None:
                resource_dir = pak.parent
        except Exception:
            pass

    if resource_dir is not None:
        os.environ[
            "QTWEBENGINE_RESOURCES_PATH"
        ] = str(resource_dir)

    # 2) WebEngine locale packs
    locale_dir = None
    for candidate in (
        pyside_dir / "Qt" / "translations" / "qtwebengine_locales",
        pyside_dir / "translations" / "qtwebengine_locales",
    ):
        if candidate.exists() and candidate.is_dir():
            locale_dir = candidate
            break

    if locale_dir is None:
        try:
            for pack in pyside_dir.rglob("ja.pak"):
                if (
                    pack.parent.name
                    == "qtwebengine_locales"
                ):
                    locale_dir = pack.parent
                    break
        except Exception:
            pass

    if locale_dir is not None:
        os.environ[
            "QTWEBENGINE_LOCALES_PATH"
        ] = str(locale_dir)

    # 3) QtWebEngineProcess
    process_path = None
    for candidate in (
        pyside_dir / "Qt" / "bin" / "QtWebEngineProcess.exe",
        pyside_dir / "QtWebEngineProcess.exe",
    ):
        if candidate.exists():
            process_path = candidate
            break

    if process_path is None:
        try:
            process_path = next(
                pyside_dir.rglob(
                    "QtWebEngineProcess.exe"
                ),
                None,
            )
        except Exception:
            pass

    if process_path is not None:
        os.environ[
            "QTWEBENGINEPROCESS_PATH"
        ] = str(process_path)

    # 4) Japanese-first Chromium language
    chromium_flags = os.environ.get(
        "QTWEBENGINE_CHROMIUM_FLAGS",
        "",
    )

    if "--lang=" not in chromium_flags:
        chromium_flags = (
            chromium_flags
            + " --lang=ja-JP"
        ).strip()

    os.environ[
        "QTWEBENGINE_CHROMIUM_FLAGS"
    ] = chromium_flags


configure_qt_webengine_paths()

from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QApplication

QLocale.setDefault(
    QLocale(
        QLocale.Language.Japanese,
        QLocale.Country.Japan,
    )
)

# QtWebEngineを含むMainWindowは最後にimportする。
from app.main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Chappy Hub")
    app.setOrganizationName("ChappyHub")

    project_root = Path(__file__).resolve().parent
    window = MainWindow(project_root)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
