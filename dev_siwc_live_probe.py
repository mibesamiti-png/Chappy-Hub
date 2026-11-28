"""Windows-only, manually invoked SIWC live probe. Never prints credentials."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from app.siwc_protocol import new_host_id, text_request, ProtocolError
from app.siwc_login import Session, receive_code, exchange, list_models
from app.siwc_transport import infer_once, answer_text

FIXTURE = "CHAPPY_SIWC_LIVE_OK"


class WindowsVault:
    """DPAPI current-user encrypted state; one account registration for this probe."""
    def __init__(self):
        if os.name != "nt":
            raise ProtocolError("live probe requires Windows")
        import win32crypt
        self.crypto = win32crypt
        root = os.environ.get("LOCALAPPDATA")
        if not root:
            raise ProtocolError("LOCALAPPDATA unavailable")
        self.path = Path(root) / "ChappyHub" / "siwc-probe" / "state.dpapi"

    def load(self):
        if not self.path.exists():
            state = {"host_id": new_host_id(), "session": None}
            self.save(state)
            return state
        try:
            raw = self.crypto.CryptUnprotectData(self.path.read_bytes(), None, None, None, 1)[1]
            state = json.loads(raw)
            if not isinstance(state, dict) or not isinstance(state.get("host_id"), str):
                raise ValueError()
            return state
        except Exception:
            raise ProtocolError("protected credential record unreadable; no replacement made") from None

    def save(self, state):
        tmp = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            blob = self.crypto.CryptProtectData(json.dumps(state).encode("utf-8"),
                "Chappy Hub SIWC probe", None, None, None, 1)
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
                tmp = Path(f.name)
                f.write(blob)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except Exception:
            raise ProtocolError("protected credential save failed") from None
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description="Chappy Hub official SIWC live connection probe")
    p.add_argument("--reauthorize", action="store_true", help="Explicitly reauthorize the saved account")
    args = p.parse_args()
    stage = "vault"
    report = {"scope":"siwc_live_probe", "auth":False, "catalog":False,
              "inference":False, "exact_match":False}
    try:
        # Fail before opening any browser when dependencies are missing.
        import jwt
        vault = WindowsVault()
        state = vault.load()
        session = Session(**state["session"]) if state.get("session") else None
        stage = "authorization"
        if session is None or args.reauthorize or time.time() >= session.expires_at:
            if input("Continue with ChatGPT (official browser authorization)? [y/N] ").strip().lower() != "y":
                raise ProtocolError("user cancelled")
            pending, fields = receive_code(state["host_id"], session.client_id if session else "")
            session = exchange(pending, fields, expected_subject=session.subject if session else None)
            state["session"] = asdict(session)
            vault.save(state)
        report["auth"] = True
        stage = "catalog"
        catalog = list_models(session)
        report["catalog"] = True
        report["model_count"] = len(catalog)
        if not catalog:
            raise ProtocolError("no visible models")
        for index, model in enumerate(catalog, 1):
            print("%d: %s (%s)" % (index, model["display_name"], model["slug"]))
        stage = "model_selection"
        selection = input("Model number for one short test (Enter to skip): ").strip()
        if not selection:
            print(json.dumps(report, ensure_ascii=True, indent=2))
            return 0
        if not selection.isdigit() or not 1 <= int(selection) <= len(catalog):
            raise ProtocolError("invalid model choice")
        model = catalog[int(selection)-1]["slug"]
        report["model"] = model
        stage = "inference"
        req = text_request(model, [{"role":"user","content":"Reply with exactly: "+FIXTURE}], catalog)
        response = infer_once(session, req)
        report["inference"] = True
        report["exact_match"] = answer_text(response).strip() == FIXTURE
        report["ok"] = report["exact_match"]
    except ProtocolError as exc:
        report.update(ok=False, stage=stage, error=str(exc))
    except (KeyboardInterrupt, EOFError):
        report.update(ok=False, stage=stage, error="cancelled")
    except ImportError:
        report.update(ok=False, stage=stage, error="required dependency missing")
    except Exception:
        report.update(ok=False, stage=stage, error="unexpected probe error")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
