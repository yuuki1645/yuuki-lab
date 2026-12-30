"""Read-only observations for the SM105BL workbench. No drive decisions."""
from collections import Counter, deque
from math import isfinite


class Review:
    def __init__(self, ids):
        self.ids = ids
        self.nodes = {node: Counter() for node in [*ids, 19, 29]}
        self.first_error = {}
        self.previous = None
        self.previous_drive = None
        self.first_reply = None
        self.loss_after_reply = None
        self.changes = deque(maxlen=200)
        self.change_count = 0
        self.no_reply = 0
        self.first_loss = None
        self.stop_records = []

    def sample(self, t, data, row):
        for node in data["joints"] + data["feet"]:
            key, status = node["id"], node["status"]
            self.nodes[key][status] += 1
            if status != "ok":
                self.first_error.setdefault(key, t)
        if any(row["response"]):
            if self.first_reply is None:
                self.first_reply = t
        else:
            if self.first_reply is not None and self.loss_after_reply is None:
                self.loss_after_reply = t
            self.no_reply += 1
            if self.first_loss is None:
                self.first_loss = t

        drive = data["drive"]
        mode = drive["mode"]
        torque = row["torque"]
        off = [node for node, before, now in zip(self.ids, self.previous or [], torque)
               if before == 1 and now == 0]
        state = mode, drive.get("fault"), drive.get("fault_ch"), drive.get("unconfirmed")
        changed = state != self.previous_drive
        if off or (changed and (mode == "fault" or (mode == "idle" and
                (self.previous_drive is not None or drive.get("unconfirmed"))))):
            self.change_count += 1
            self.changes.append(dict(t=t, mode=mode, off=off, fault=drive.get("fault"),
                                     ch=drive.get("fault_ch"), pending=drive.get("unconfirmed"),
                                     request_id=drive.get("request_id"), seq=data["seq"]))
        self.previous, self.previous_drive = torque, state

    def record(self, t, data):
        if (data.get("stage") == "stop_requested"
                or data.get("reason") in ("OFF_REPORTED", "OFF_UNCONFIRMED", "REQUEST_OBSERVED")
                or (data.get("stage") == "dispatch" and data.get("op") == "stop")):
            self.stop_records.append((t, data))

    def trace(self):
        # Bridge requests carry no ID. Only dispatch -> observation can be
        # joined by ID. Never assign a cause solely from timestamp proximity.
        pending = None
        sent = {}
        reports = {}
        rows = []
        for t, item in sorted(self.stop_records, key=lambda pair: pair[0]):
            stage, reason, rid = item.get("stage"), item.get("reason"), item.get("request_id")
            if stage == "stop_requested":
                pending = dict(t=t, source=item.get("source"), reason=reason)
                rows.append(pending)
            elif stage == "dispatch" and rid is not None:
                if pending is None or t - pending["t"] > 2:
                    pending = dict(t=t)
                    rows.append(pending)
                pending.update(request_id=rid, dispatch=t)
                sent[rid] = pending
                pending = None
            elif item.get("source") == "core" and rid is not None:
                if reason == "REQUEST_OBSERVED" and rid in sent:
                    sent[rid].update(observed=t, mode=item.get("mode"), pending=item.get("unconfirmed"))
                elif reason in ("OFF_REPORTED", "OFF_UNCONFIRMED"):
                    reports[rid, item.get("seq")] = reason
        for change in self.changes:
            rid = change["request_id"]
            change["report"] = reports.get((rid, change["seq"]))
            request = sent.get(rid)
            # Show feedback transitions separately even when a dispatch matches.
            if request and request["dispatch"] <= change["t"]:
                change["dispatch"] = request["dispatch"]
            rows.append(change)
        rows.sort(key=lambda row: row["t"])
        return rows[-200:], len(rows) + self.change_count - len(self.changes)

    def summary(self, columns):
        traces, total = self.trace()
        nodes = []
        for ch, (node, counts) in enumerate(self.nodes.items()):
            entry = dict(id=node, counts=dict(counts), first_error=self.first_error.get(node))
            if ch < len(self.ids):
                temps = columns.values(f"j{ch}.temp_c")
                valid = (i for i, value in enumerate(temps) if isfinite(value))
                first = next(valid, None)
                if first is not None:
                    peak = max(range(first, len(temps)), key=lambda i: temps[i])
                    entry.update(peak=temps[peak], rise=temps[peak] - temps[first],
                                 peak_time=columns.t_off[peak])
            nodes.append(entry)
        crc = columns.values("sys.crc_delta")
        errors = deque(maxlen=100)
        error_count = 0
        for i, value in enumerate(crc):
            if value > 0:
                errors.append(dict(t=columns.t_off[i], count=int(value)))
                error_count += 1
        return dict(traces=traces, trace_count=total, nodes=nodes, all_missing=self.no_reply,
                    first_loss=self.first_loss, first_reply=self.first_reply,
                    loss_after_reply=self.loss_after_reply, crc=list(errors), crc_count=error_count)
