"""Existing Hub recording REST contract; no actuator command route."""
def register_record_routes(app, store, start, stop):
    from flask import jsonify, request
    @app.get("/api/m5/record/status")
    def record_status():
        if store is None:
            return jsonify({"ok": False, "error": "store missing"}), 500
        body = store.status()
        body["ok"] = True
        return jsonify(body)

    @app.post("/api/m5/record/start")
    def record_start():
        return jsonify(start(request.get_json(silent=True) or {}))

    @app.post("/api/m5/record/stop")
    def record_stop():
        return jsonify(stop())

    @app.get("/api/m5/recordings")
    def recordings_list():
        if store is None:
            return jsonify({"ok": False, "error": "store missing"}), 500
        return jsonify({"ok": True, "recordings": store.list_recordings()})

    @app.get("/api/m5/recordings/<rec_id>")
    def recording_get(rec_id: str):
        if store is None:
            return jsonify({"ok": False, "error": "store missing"}), 500
        row = store.get_recording(rec_id)
        if row is None:
            return jsonify({"ok": False, "error": "not found"}), 404
        row["ok"] = True
        return jsonify(row)

    @app.get("/api/m5/recordings/<rec_id>/frames")
    def recording_frames(rec_id: str):
        if store is None:
            return jsonify({"ok": False, "error": "store missing"}), 500
        if store.get_recording(rec_id) is None:
            return jsonify({"ok": False, "error": "not found"}), 404
        try:
            offset = int(request.args.get("offset", 0))
            limit = int(request.args.get("limit", 4000))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "bad query"}), 400
        frames, total = store.read_frames(rec_id, offset, limit)
        return jsonify(
            {
                "ok": True,
                "id": rec_id,
                "offset": max(0, offset),
                "total": total,
                "frames": frames,
            }
        )

    @app.patch("/api/m5/recordings/<rec_id>")
    def recording_patch(rec_id: str):
        if store is None:
            return jsonify({"ok": False, "error": "store missing"}), 500
        body = request.get_json(silent=True) or {}
        name = body["name"] if "name" in body else None
        notes = body["notes"] if "notes" in body else None
        camera = body["camera"] if "camera" in body else None
        if name is not None and not isinstance(name, str):
            return jsonify({"ok": False, "error": "name"}), 400
        if notes is not None and not isinstance(notes, str):
            return jsonify({"ok": False, "error": "notes"}), 400
        if camera is not None and not isinstance(camera, dict):
            return jsonify({"ok": False, "error": "camera"}), 400
        row = store.patch(rec_id, name=name, notes=notes, camera=camera)
        if row is None:
            return jsonify({"ok": False, "error": "not found"}), 404
        row["ok"] = True
        return jsonify(row)

    @app.delete("/api/m5/recordings/<rec_id>")
    def recording_delete(rec_id: str):
        if store is None:
            return jsonify({"ok": False, "error": "store missing"}), 500
        ok, err = store.delete(rec_id)
        if not ok:
            return jsonify({"ok": False, "error": err}), 400
        return jsonify({"ok": True, "id": rec_id})


