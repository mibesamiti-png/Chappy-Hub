"""Separate integrated launch entry; existing foundation distribution remains unchanged."""
from pathlib import Path
from hub_launch import exclusive
from dev_siwc_desktop import _main_foundation
from app.integrated_ui import IntegratedApp

if __name__=="__main__":
    with exclusive(Path(__file__).resolve().parent):
        _main_foundation(IntegratedApp)
