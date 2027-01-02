import type { ImuLink } from "./WaistImu";
import { compatible } from "./jointControlRules";
import type { DriveCommand, DriveReply, SimAction } from "./ver002Types";
import { useCallback, useEffect, useRef, useState } from "react";
import { io, type Socket } from "socket.io-client";
import { getIsaacHubSocketUrl, getM5TelemetrySocketUrl } from "@/shared/constants";
import { M5_EVENTS_MAX, type M5Cmd, type M5EventAppend, type M5EventSnapshot, type M5Frame, type M5Hello, type M5HistoryPoint, type M5RecordStatus, type M5Status } from "./types";
import { frameToHistory } from "./types";
import { appendVer002History, appendComparisonHistory, emptyComparisonHistory, type ComparisonHistory, type Ver002History, type Ver002State } from "./ver002Types";

export type M5WsStatus = "disconnected" | "connecting" | "connected";

/** 実機の ver002_bridge（:8794）か、Isaac の橋（:8795）か */
export type M5LinkSource = "ver002" | "isaac";

const HISTORY_MAX = 160;

function applyHello(
  hello: M5Hello,
  setStatus: (v: M5Status | null) => void,
  setFrame: (v: M5Frame | null) => void,
  applyEventSnapshot: (snap: M5EventSnapshot | string[]) => void,
  historyRef: { current: M5HistoryPoint[] },
  setHistory: (v: M5HistoryPoint[]) => void
): void {
  if (hello.status) setStatus(hello.status);
  if (hello.frame) {
    setFrame(hello.frame);
    const pt = frameToHistory(hello.frame);
    historyRef.current = [pt];
    setHistory([pt]);
  } else if (hello.frame === null) {
    setFrame(null);
  }
  if (hello.events) applyEventSnapshot(hello.events);
}

function applyHelloRecord(
  hello: M5Hello,
  setRecordStatus: (v: M5RecordStatus | null) => void
): void {
  if (hello.record) setRecordStatus(hello.record);
}

export type M5TelemetryStream = ImuLink & {
  wsStatus: M5WsStatus;
  /** つながった側。未接続のあいだは null */
  source: M5LinkSource | null;
  url: string;
  status: M5Status | null;
  frame: M5Frame | null;
  events: string[];
  eventHeadSeq: number;
  eventTailSeq: number;
  recordStatus: M5RecordStatus | null;
  history: M5HistoryPoint[];
  lastError: string | null;
  ver002: Ver002State | null;
  ver002History: (Ver002History | null)[];
  comparisonHistory: ComparisonHistory;
  ver002Fresh: boolean;
  send: (cmd: M5Cmd) => void;
  sendSim: (action: SimAction, reply: (ok: boolean) => void) => void;
  sendDrive: (cmd: DriveCommand, reply?: (result: DriveReply) => void) => void;
  ownsDrive: (owner: string | null) => boolean;
  reconnect: () => void;
};

/**
 * 実機は ver002_bridge.py（:8794）、シミュは isaac_hub_bridge.py（:8795）。
 * 先に :8794 を試し、無ければ :8795 へつなぐ。両方は同時に動かさない前提。
 */
export function useM5TelemetryStream(active: boolean): M5TelemetryStream {
  const [ver002, setVer002] = useState<Ver002State | null>(null);
  const [ver002History, setVer002History] = useState<(Ver002History | null)[]>([]);
  const [comparisonHistory, setComparisonHistory] = useState(emptyComparisonHistory);
  const [ver002Fresh, setVer002Fresh] = useState(false);
  const ver002Ref = useRef(false);
  const [wsStatus, setWsStatus] = useState<M5WsStatus>("disconnected");
  const [status, setStatus] = useState<M5Status | null>(null);
  const [frame, setFrame] = useState<M5Frame | null>(null);
  const [events, setEvents] = useState<string[]>([]);
  const [eventHeadSeq, setEventHeadSeq] = useState(0);
  const [eventTailSeq, setEventTailSeq] = useState(0);
  const eventTailRef = useRef(0);
  const eventLenRef = useRef(0);
  const [recordStatus, setRecordStatus] = useState<M5RecordStatus | null>(null);
  const [history, setHistory] = useState<M5HistoryPoint[]>([]);
  const [lastError, setLastError] = useState<string | null>(null);
  const [url, setUrl] = useState(() => getM5TelemetrySocketUrl());
  const [source, setSource] = useState<M5LinkSource | null>(null);
  const [socketGen, setSocketGen] = useState(0);
  const socketRef = useRef<Socket | null>(null);
  const historyRef = useRef<M5HistoryPoint[]>([]);

  const reconnect = useCallback(() => {
    setSocketGen((g) => g + 1);
  }, []);

  const send = useCallback((cmd: M5Cmd) => {
    const socket = socketRef.current;
    if (!socket?.connected) return;
    if (ver002Ref.current || source === "ver002" ||
        new URLSearchParams(window.location.search).get("source") === "ver002") {
      if (cmd.op === "record_start" || cmd.op === "record_stop") socket.emit("m5/cmd", cmd);
      return;
    }
    if (cmd.op === "joint" || cmd.op === "home") {
      if (source !== "isaac") return;
      socket.emit("m5/cmd", cmd);
      return;
    }
    // Simulator policy / manual commands remain independent.
    if (source === "isaac") socket.emit("m5/cmd", cmd);
  }, [source]);

  // Keep the 25 Hz channel local to the IMU panel, outside the joint UI.
  const subscribeImu = useCallback<ImuLink["subscribeImu"]>(receive => {
    const socket = socketRef.current;
    socket?.on("ver002/imu", receive);
    return () => { socket?.off("ver002/imu", receive); };
  }, []);
  const calibrateImu = useCallback<ImuLink["calibrateImu"]>((session, action, done) => {
    const socket = socketRef.current;
    if (!socket?.connected || !ver002Ref.current) return done("実機未接続");
    socket.volatile.timeout(2500).emit("ver002/imu/calibrate", {session, action},
      (err: Error | null, result?: DriveReply) => done(err ? "応答を確認できません" :
        result?.ok ? (action === "yaw" ? "Yaw をリセットしました" : "補正設定を保存しました") :
          result?.error ?? "補正できません"));
  }, []);

  const sendSim = useCallback((action: SimAction, reply: (ok: boolean) => void) => {
    const socket = socketRef.current;
    if (!socket?.connected || !ver002Ref.current) return reply(false);
    socket.volatile.timeout(1000).emit("ver002/sim", action, (err: Error | null, result?: DriveReply) =>
      reply(!err && result?.ok === true));
  }, []);

  const sendDrive = useCallback((cmd: DriveCommand, reply?: (result: DriveReply) => void) => {
    const socket = socketRef.current;
    if (!socket?.connected || !ver002Ref.current) {
      reply?.({ok:false,error:"実機ブリッジ未接続"});
      return;
    }
    // Never buffer motion across disconnect/reconnect. A dropped stop is backed
    // up by the independent firmware lease expiry (protective hold on new firmware).
    socket.volatile.timeout(500).emit("ver002/control", cmd, (err: Error | null, result: DriveReply) => {
      reply?.(err || !result ? {ok:false,error:"指令応答なし（停止してください）"} : result);
    });
  }, []);
  const ownsDrive = useCallback((owner: string | null) => Boolean(owner && socketRef.current?.id === owner), []);

  useEffect(() => {
    if (!active) return;

    setWsStatus("connecting");
    setLastError(null);
    setFrame(null);
    setStatus(null);
    setRecordStatus(null);
    setEvents([]);
    setEventHeadSeq(0);
    setEventTailSeq(0);
    eventTailRef.current = 0;
    setVer002Fresh(false);
    setVer002History([]);
    setComparisonHistory(emptyComparisonHistory());
    historyRef.current = [];
    setHistory([]);

    const atomUrl = getM5TelemetrySocketUrl();
    const isaacUrl = getIsaacHubSocketUrl();
    let cancelled = false;
    let ver002Timer: number | undefined;
    const requestedSource = new URLSearchParams(window.location.search).get("source");
    const markVer002Stale = () => {
      window.clearTimeout(ver002Timer);
      setVer002Fresh(false);
      setVer002History([]);
      setComparisonHistory(emptyComparisonHistory());
      if (ver002Ref.current) setFrame(null);
    };

    const applyEventSnapshot = (raw: M5EventSnapshot | string[]) => {
      // 接続直後は全文。以降は m5/events/append だけ来る
      let lines: string[] = [];
      let seq = 0;
      if (Array.isArray(raw)) {
        // 旧: 新しい行が先頭。時系列に直す
        lines = raw.slice().reverse();
        seq = lines.length;
      } else if (raw && Array.isArray(raw.lines)) {
        lines = raw.lines.slice();
        seq = Number(raw.seq) || lines.length;
      }
      if (lines.length > M5_EVENTS_MAX) {
        lines = lines.slice(lines.length - M5_EVENTS_MAX);
      }
      setEvents(lines);
      const tail = seq;
      const head = lines.length ? tail - lines.length + 1 : 0;
      setEventHeadSeq(head);
      setEventTailSeq(tail);
      eventTailRef.current = tail;
      eventLenRef.current = lines.length;
    };

    // connect より前に購読しないと、サーバが接続直後に出す m5/hello を取りこぼす。
    const watch = (live: Socket, physical: boolean) => {
      live.on("ver002/state", (payload: Ver002State) => {
        if (!physical || cancelled) return;
        if (!compatible(payload)) {
          markVer002Stale();
          setLastError("実機ブリッジのプロトコルまたは操作モードが非対応です");
          return;
        }
        ver002Ref.current = true;
        setFrame(payload.streaming ? payload.frame : null);
        setVer002(payload);
        if (payload.events && payload.events.seq !== eventTailRef.current) applyEventSnapshot(payload.events);
        setVer002Fresh(true);
        setVer002History((prev) => appendVer002History(prev, payload));
        setComparisonHistory(prev => appendComparisonHistory(prev, payload));
        window.clearTimeout(ver002Timer);
        ver002Timer = window.setTimeout(markVer002Stale, 3000);
      });
      if (!physical) live.on("m5/hello", (payload: M5Hello) => {
        if (cancelled) return;
        // Isaac has its own HELLO and payload contract.
        ver002Ref.current = false;
        setVer002(null);
        markVer002Stale();
        applyHello(
          payload ?? {},
          setStatus,
          setFrame,
          applyEventSnapshot,
          historyRef,
          setHistory
        );
        applyHelloRecord(payload ?? {}, setRecordStatus);
      });
      if (!physical) live.on("m5/status", (payload: M5Status) => {
        setStatus(payload);
      });
      if (!physical) live.on("m5/frame", (payload: M5Frame | null) => {
        setFrame(payload);
        if (!payload) return;
        const next = [...historyRef.current, frameToHistory(payload)];
        if (next.length > HISTORY_MAX) next.splice(0, next.length - HISTORY_MAX);
        historyRef.current = next;
        setHistory(next);
      });
      if (!physical) live.on("m5/events", (payload: M5EventSnapshot | string[]) => {
        applyEventSnapshot(payload);
      });
      if (!physical) live.on("m5/events/append", (payload: M5EventAppend) => {
        const batch = Array.isArray(payload?.lines) ? payload.lines : [];
        const fresh = batch.filter((row) => Number(row.seq) > eventTailRef.current);
        if (!fresh.length) return;
        const tail = Number(fresh[fresh.length - 1]!.seq);
        const nextLen = Math.min(M5_EVENTS_MAX, eventLenRef.current + fresh.length);
        eventLenRef.current = nextLen;
        eventTailRef.current = tail;
        setEventTailSeq(tail);
        setEventHeadSeq(nextLen ? tail - nextLen + 1 : 0);
        setEvents((prev) => {
          const next = prev.concat(fresh.map((row) => String(row.text ?? "")));
          return next.length > M5_EVENTS_MAX ? next.slice(next.length - M5_EVENTS_MAX) : next;
        });
      });
      live.on("m5/record", (payload: M5RecordStatus) => {
        setRecordStatus(payload);
      });
    };

    const probe = (linkUrl: string, physical: boolean) =>
      new Promise<Socket | null>((resolve) => {
        const candidate = io(linkUrl, {
          transports: ["polling", "websocket"],
          reconnection: false,
          timeout: 1200,
        });
        watch(candidate, physical);
        let settled = false;
        const finish = (found: Socket | null) => {
          if (settled) return;
          settled = true;
          window.clearTimeout(timer);
          if (!found) candidate.close();
          resolve(found);
        };
        const timer = window.setTimeout(() => finish(null), 1400);
        candidate.on("connect", () => finish(candidate));
        candidate.on("connect_error", () => finish(null));
      });

    const failMessage = requestedSource === "ver002"
      ? `Ver_002 ブリッジに接続できません（${atomUrl}）。npm run dev:ver002 を起動してください。`
      : `ブリッジに接続できません（${atomUrl} / ${isaacUrl}）。` +
        "実機は `npm run dev:ver002`、シミュは Isaac の橋を起動してください。";

    const connectLoop = async () => {
      while (!cancelled) {
        setWsStatus("connecting");
        const atomSock = requestedSource === "isaac" ? null : await probe(atomUrl, true);
        if (cancelled) {
          atomSock?.close();
          return;
        }
        if (atomSock) {
          bind(atomSock, "ver002", atomUrl);
          return;
        }
        const isaacSock = requestedSource === "ver002" ? null : await probe(isaacUrl, false);
        if (cancelled) {
          isaacSock?.close();
          return;
        }
        if (isaacSock) {
          bind(isaacSock, "isaac", isaacUrl);
          return;
        }
        setLastError(failMessage);
        setWsStatus("disconnected");
        await new Promise((r) => window.setTimeout(r, 800));
      }
    };

    const bind = (live: Socket, linkSource: M5LinkSource, linkUrl: string) => {
      socketRef.current = live;
      setUrl(linkUrl);
      setSource(linkSource);
      setLastError(null);
      setWsStatus("connected");
      live.once("disconnect", () => {
        if (cancelled) return;
        socketRef.current = null;
        markVer002Stale();
        setSource(null);
        setFrame(null);
        setStatus(null);
        setRecordStatus(null);
        historyRef.current = [];
        setHistory([]);
        setWsStatus("disconnected");
        void connectLoop();
      });
    };

    void connectLoop();

    return () => {
      cancelled = true;
      window.clearTimeout(ver002Timer);
      socketRef.current?.disconnect();
      socketRef.current = null;
    };
  }, [active, socketGen]);

  return {
    wsStatus,
    source,
    url,
    status,
    frame,
    events,
    eventHeadSeq,
    eventTailSeq,
    recordStatus,
    history,
    lastError,
    ver002,
    ver002History,
    comparisonHistory,
    ver002Fresh,
    send,
    sendDrive,
    sendSim,
    subscribeImu,
    calibrateImu,
    ownsDrive,
    reconnect,
  };
}
