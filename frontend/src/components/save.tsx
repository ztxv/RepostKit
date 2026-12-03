// "Save Video": deliver the video into the owner's Telegram chat as native media, where
// Telegram's own controls save it (e.g. "Save to Photos" on iPhone). A conventional file
// download stays available as a secondary option and as a user preference.
//
// The upload runs in the background on the server; this component only shows its state,
// so the Mini App stays fully usable (and the video keeps playing) while it's sending.

import { Check, Download, RotateCcw, Send } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { absolute, ApiError, errorMessage, get, post } from "../lib/api";
import { canDownloadFile, closeApp, downloadFile, haptic, insideTelegram, openExternal } from "../lib/telegram";
import { useToast } from "../lib/toast";
import type { Delivery } from "../lib/types";
import { Button } from "./ui";

const POLL_MS = 1200;
const MAX_POLL_MS = 15 * 60 * 1000;

type Phase = "idle" | "sending" | "sent" | "failed";

/** Track one video's Telegram delivery: start it, poll while it's sending, report the outcome. */
export function useVideoDelivery(id: number, enabled: boolean) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [result, setResult] = useState<Delivery | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | null>(null);
  const alive = useRef(true);
  const toast = useToast();

  const stop = () => {
    if (timer.current != null) window.clearTimeout(timer.current);
    timer.current = null;
  };

  const settle = useCallback(
    (d: Delivery, announce: boolean) => {
      if (!alive.current) return;
      setResult(d);
      if (d.status === "sent") {
        setPhase("sent");
        setError(null);
        if (announce) {
          haptic.notify(d.outcome === "preview" || d.as_video === false ? "warning" : "success");
          if (d.repeat) toast.success("Already sent — check your Telegram chat");
        }
      } else if (d.status === "failed") {
        setPhase("failed");
        setError(d.message ?? "Delivery failed.");
        if (announce) haptic.notify("error");
      } else if (d.status === "sending") {
        setPhase("sending");
      } else {
        setPhase("idle");
      }
    },
    [toast],
  );

  const poll = useCallback(
    (startedAt: number) => {
      stop();
      timer.current = window.setTimeout(async () => {
        try {
          const d = await get<Delivery>(`api/media/${id}/send`);
          if (d.status === "sending" && Date.now() - startedAt < MAX_POLL_MS) {
            settle(d, false);
            poll(startedAt);
          } else {
            settle(d, true);
          }
        } catch {
          // A brief network hiccup: keep waiting rather than reporting a false failure.
          if (Date.now() - startedAt < MAX_POLL_MS) poll(startedAt);
        }
      }, POLL_MS);
    },
    [id, settle],
  );

  // Returning to a video while its upload is still running picks the state back up.
  useEffect(() => {
    alive.current = true;
    if (enabled) {
      get<Delivery>(`api/media/${id}/send`)
        .then((d) => {
          if (d.status === "sending") {
            settle(d, false);
            poll(Date.now());
          }
        })
        .catch(() => undefined);
    }
    return () => {
      alive.current = false;
      stop();
    };
  }, [id, enabled, poll, settle]);

  const send = useCallback(
    async (again = false) => {
      if (phase === "sending") return; // never start a second upload from repeated taps
      setPhase("sending");
      setError(null);
      try {
        const d = await post<Delivery>(`api/media/${id}/send`, { what: "video", again });
        if (d.status === "sending") {
          settle(d, false);
          poll(Date.now());
        } else {
          settle(d, true);
        }
      } catch (e) {
        if (!alive.current) return;
        setPhase("failed");
        setError(e instanceof ApiError ? e.message : errorMessage(e));
        haptic.notify("error");
      }
    },
    [id, phase, poll, settle],
  );

  return { phase, result, error, send };
}

/** Conventional file download (the pre-V2.2 behaviour, now secondary). */
export async function downloadVideoFile(downloadUrl: string, id: number): Promise<void> {
  const url = absolute(downloadUrl);
  if (canDownloadFile()) {
    const ok = await downloadFile(url, `repostkit-${id}.mp4`);
    if (ok) return;
  }
  openExternal(url);
}

function sentLabel(d: Delivery | null): string {
  if (d?.outcome === "preview") return "Preview sent to Telegram";
  if (d?.as_video === false) return "Sent to Telegram as a file";
  return "Sent to Telegram";
}

/**
 * The detail screen's save control. With the "Telegram chat" preference (default) the
 * primary button delivers natively; with "Download file" it downloads, and the other
 * method stays one tap away.
 */
export function SaveVideo({
  id,
  downloadUrl,
  method,
  telegram,
}: {
  id: number;
  downloadUrl: string | null;
  method: "telegram" | "file";
  telegram: boolean;
}) {
  const { phase, result, error, send } = useVideoDelivery(id, telegram);
  const toast = useToast();
  const native = telegram && method === "telegram";

  if (!native) {
    if (!downloadUrl) return null;
    return (
      <div className="save-video">
        <Button variant="tonal" block icon={Download} onClick={() => downloadVideoFile(downloadUrl, id)}>
          Download File
        </Button>
        {telegram && (
          <button type="button" className="save-alt" onClick={() => send()} disabled={phase === "sending"}>
            {phase === "sending" ? "Sending to Telegram…" : phase === "sent" ? sentLabel(result) : "Send to Telegram instead"}
          </button>
        )}
        {phase === "failed" && error && <p className="save-note error" role="alert">{error}</p>}
      </div>
    );
  }

  const label = phase === "sending" ? "Sending video…" : phase === "sent" ? sentLabel(result) : phase === "failed" ? "Delivery failed — Retry" : "Save Video";
  const icon = phase === "sent" ? Check : phase === "failed" ? RotateCcw : Send;
  return (
    <div className="save-video" aria-live="polite">
      <Button
        variant={phase === "sent" ? "secondary" : "tonal"}
        block
        icon={phase === "sending" ? undefined : icon}
        loading={phase === "sending"}
        className={phase === "sent" ? "is-sent" : phase === "failed" ? "is-failed" : undefined}
        onClick={() => (phase === "sent" ? toast.success("Already in your Telegram chat") : send())}
      >
        {label}
      </Button>
      {phase === "idle" && <p className="save-note">Sends the video to your RepostKit chat, ready to save to your gallery.</p>}
      {phase === "sending" && <p className="save-note">Uploading to Telegram — you can keep using the app.</p>}
      {phase === "sent" && (
        <p className="save-note">
          {result?.outcome === "preview"
            ? "The original is over Telegram's upload limit, so a lighter preview was sent. The original stays on your RepostKit machine."
            : result?.as_video === false
              ? "This format can't play inside Telegram, so it was sent as a file."
              : "Open your RepostKit chat, tap the video, then use Telegram's save option (on iPhone: Save to Photos)."}
          <span className="save-links">
            <button type="button" className="link-btn" onClick={() => send(true)}>
              Send again
            </button>
            {insideTelegram() && (
              <button type="button" className="link-btn" onClick={closeApp}>
                Close app
              </button>
            )}
          </span>
        </p>
      )}
      {phase === "failed" && error && (
        <p className="save-note error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
