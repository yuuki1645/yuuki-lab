"""Offline salvage into a separate take. Never change the interrupted original."""
from datetime import datetime, timedelta
import json
import re

from private_storage import check_tree, settings
from ver002_archive import TAKE, read_json, verify
from ver002_take import FORMAT, STREAMS, Take, atomic, encode


def recover(roots, relative):
    if not re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2}/" + TAKE.pattern, relative):
        raise ValueError("Expected YYYY/MM/DD/NNN_HHMMSS")
    folder = roots.local / "experiments" / relative
    check_tree(folder)
    if (folder / "manifest.json").exists():
        raise ValueError("Already finalized")
    meta = read_json(folder / ".open.json")
    context = read_json(folder / "context.json")
    if meta["format_id"] != FORMAT or context["format_id"] != FORMAT:
        raise ValueError("Unknown format")
    started = datetime.fromisoformat(meta["started_at"])
    take = Take(roots, boot_id=context["boot_id"], git_commit=context["git_commit"],
                firmware=context["firmware"], controls=context["controls"], started_at=started,
                name="中断記録の復旧", notes="末尾の欠落件数は不明")
    try:
        take.meta.update(recovered_from=meta["experiment_id"], loss_unknown=True)
        atomic(take.path / "context.json", encode(context))
        check_tree(folder / "schema.md")
        atomic(take.path / "schema.md", (folder / "schema.md").read_text(encoding="utf-8"))
        last = skipped = 0
        streams = STREAMS + (("imu",) if (folder / "imu.jsonl").is_file() else ())
        for stream in streams:
            path = folder / (stream + ".jsonl")
            check_tree(path)
            with path.open("rb") as source:
                for line in source:
                    if not line.endswith(b"\n"):
                        skipped += 1
                        break
                    row = json.loads(line)
                    stamp = row["t_ns"]
                    if type(stamp) is not int or stamp < 0:
                        raise ValueError("Invalid timestamp")
                    take.append(stream, row["data"], received_ns=take.start_ns + stamp)
                    last = max(last, stamp)
        if not any(take.counts.values()):
            raise ValueError("No complete rows")
        result = take.finish("INTERRUPTED", dropped=skipped, end_ns=take.start_ns + last,
                             ended_at=started + timedelta(microseconds=last // 1000))
        verify(result)
        return result
    finally:
        take.abort()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("relative", help="YYYY/MM/DD/NNN_HHMMSS")
    print(recover(settings(), parser.parse_args().relative))
