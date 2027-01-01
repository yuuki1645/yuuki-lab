"""Exercise only the local comparison bridge and running Isaac Sim. No USB."""
from pathlib import Path
import sys
import time

import requests
import socketio

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "robot_description"))
from hub_link import HUB_PORT
from ver002_sync import MAX_AGE, MODEL, NAMES, NS, PRESETS, sync_now_ns


def check(client):
    def exchange(command=None):
        return client.call("exchange", command, namespace=NS, timeout=2)

    def fresh():
        for _ in range(60):
            reply = exchange()
            packet = reply.get("packet")
            if packet:
                age = sync_now_ns() - packet["received_ns"]
                if not 0 <= age <= MAX_AGE:
                    raise RuntimeError(f"Sim sample age {age / 1e6:.3f} ms outside 0..500 ms")
                return packet
            time.sleep(.05)
        raise RuntimeError("No fresh comparison packet. Start Isaac Sim in COMPARE / FREE.")

    for action in ("reset", "crouch", "expired"):
        packet = fresh()
        stale = action == "expired"
        mode = "reset" if stale else action
        sent = sync_now_ns() - (MAX_AGE + 1 if stale else 0)
        command = dict(op="sim_sync", model=MODEL, names=NAMES, action=mode,
                       deg=list(PRESETS[mode]), revision=packet["revision"],
                       sent_ns=sent, command_id=str(sent))
        reply = exchange(command)
        if stale:
            if (reply["status"] != "stale" or reply.get("issue") != "expired"
                    or reply.get("age_ns", 0) <= MAX_AGE or reply.get("stage") != "bridge"):
                raise RuntimeError("Expected rejection of expired reset")
            print(f"PASS expired: rejected at bridge ({reply['age_ns']/1e6:.3f} ms)")
            continue
        if reply["status"] != "sent":
            raise RuntimeError(f"{mode}: {reply['status']} {reply.get('issue')}")
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            time.sleep(.05)
            current = exchange().get("packet") or {}
            ack = current.get("sync_ack") or {}
            if ack.get("command_id") == str(sent) and ack.get("action") == mode:
                if ack.get("status") != "applied":
                    raise RuntimeError(f"{mode}: {ack}")
                print(f"PASS {mode}: applied, sample age {(sync_now_ns()-current['received_ns'])/1e6:.3f} ms")
                break
        else:
            raise RuntimeError(f"{mode}: missing Isaac acknowledgement")


if __name__ == "__main__":
    with requests.Session() as http:
        http.trust_env = False
        client = socketio.Client(http_session=http, reconnection=False)
        client.connect(f"http://127.0.0.1:{HUB_PORT}", namespaces=[NS],
                       transports=["polling"], auth={"model": MODEL})
        try:
            check(client)
        finally:
            client.disconnect()
