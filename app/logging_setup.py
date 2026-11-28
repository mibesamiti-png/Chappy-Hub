import logging
from pathlib import Path


def setup_logging(logs_dir: Path):
    logs_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("chappy_hub")
    logger.setLevel(logging.INFO)

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(message)s"
    )

    file_handler = logging.FileHandler(
        logs_dir / "chappy_hub.log",
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    return logger
