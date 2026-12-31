"""Publish the check outcome before Kit can terminate the interpreter."""

import sys
import traceback


def run_check(label, launch, check, result=None):
    launcher = None
    failed = False
    try:
        if result is not None:
            result.write_text(f"Ver_002 {label} RUNNING\n", encoding="utf-8")
        launcher = launch()
        detail = check()
        message = f"Ver_002 {label} OK"
        if detail:
            message += f": {detail}"
        if result is not None:
            result.write_text(message + "\n", encoding="utf-8")
        print(message, flush=True)
    except Exception:
        failed = True
        error = f"Ver_002 {label} FAILED\n{traceback.format_exc()}"
        print(error, file=sys.stderr, flush=True)
        if result is not None:
            try:
                result.write_text(error, encoding="utf-8")
            except OSError as exc:
                print(f"Cannot write {result}: {exc}", file=sys.stderr, flush=True)
        raise
    finally:
        if launcher is not None:
            try:
                launcher.app.close()
            except SystemExit as exc:
                if failed:
                    raise SystemExit(1) from exc
                raise
