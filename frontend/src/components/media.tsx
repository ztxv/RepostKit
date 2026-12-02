import { Check, Film, Pause, Play, Star, VideoOff } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { duration, relative } from "../lib/format";
import { haptic } from "../lib/telegram";
import type { MediaSummary } from "../lib/types";
import { LazyImg, PlatformGlyph, StatusPill } from "./ui";

export function Thumb({ item, poster, children }: { item: MediaSummary; poster?: boolean; children?: React.ReactNode }) {
  const src = poster ? (item.poster_url ?? item.thumb_url) : item.thumb_url;
  return (
    <div className="thumb">
      {item.files_available ? (
        <>
          <span className="noimg" aria-hidden>
            <Film size={22} />
          </span>
          <LazyImg src={src} />
        </>
      ) : (
        <span className="noimg" aria-hidden>
          <VideoOff size={22} />
        </span>
      )}
      {children}
    </div>
  );
}

function title(item: MediaSummary) {
  return item.creator ? `@${item.creator}` : item.platform_name;
}

export function MediaCard({
  item,
  onOpen,
  selecting,
  selected,
  onToggle,
  onLongPress,
}: {
  item: MediaSummary;
  onOpen: () => void;
  selecting?: boolean;
  selected?: boolean;
  onToggle?: () => void;
  onLongPress?: () => void;
}) {
  const press = useLongPress(onLongPress);
  return (
    <button
      type="button"
      className={`mcard${selected ? " selected" : ""}`}
      aria-pressed={selecting ? selected : undefined}
      aria-label={`${title(item)}, ${item.status_label}${item.duration ? `, ${duration(item.duration)}` : ""}`}
      onClick={() => {
        if (press.fired()) return;
        haptic.tap("light");
        if (selecting) onToggle?.();
        else onOpen();
      }}
      {...press.handlers}
    >
      <Thumb item={item} poster>
        <div className="thumb-top">
          <span className="plat-chip" title={item.platform_name}>
            <PlatformGlyph platform={item.platform} size={14} />
          </span>
          {selecting ? (
            <span className="select-dot" aria-hidden>
              <Check size={15} strokeWidth={3} />
            </span>
          ) : (
            item.saved && <Star size={17} className="star" fill="currentColor" aria-label="Saved" />
          )}
        </div>
        <div className="thumb-bottom">
          <StatusPill status={item.status} onMedia />
          {item.duration ? <span className="duration">{duration(item.duration)}</span> : null}
        </div>
      </Thumb>
      <div className="mcard-meta">
        <div className="mcard-creator ellipsis">{title(item)}</div>
        <div className="mcard-caption ellipsis">{item.caption || relative(item.created_at)}</div>
      </div>
    </button>
  );
}

export function MediaRow({
  item,
  onOpen,
  selecting,
  selected,
  onToggle,
  onLongPress,
  meta,
}: {
  item: MediaSummary;
  onOpen: () => void;
  selecting?: boolean;
  selected?: boolean;
  onToggle?: () => void;
  onLongPress?: () => void;
  meta?: React.ReactNode;
}) {
  const press = useLongPress(onLongPress);
  return (
    <button
      type="button"
      className={`mrow${selected ? " selected" : ""}`}
      aria-pressed={selecting ? selected : undefined}
      onClick={() => {
        if (press.fired()) return;
        haptic.tap("light");
        if (selecting) onToggle?.();
        else onOpen();
      }}
      {...press.handlers}
    >
      <Thumb item={item} />
      <div className="mrow-body">
        <div className="mrow-title">
          <span className="ellipsis">{title(item)}</span>
          {item.saved && <Star size={14} className="star" fill="currentColor" aria-label="Saved" />}
        </div>
        <div className="mrow-sub clamp-2">{item.caption || "No caption"}</div>
        <div className="mrow-meta">
          <StatusPill status={item.status} />
          <span className="row gap-4">
            <PlatformGlyph platform={item.platform} size={12} />
            {item.platform_name}
          </span>
          {item.duration ? <span className="num">{duration(item.duration)}</span> : null}
          {meta ?? <span>{relative(item.created_at)}</span>}
        </div>
      </div>
      {selecting && (
        <span className="select-dot" style={{ borderColor: "var(--line-strong)", background: selected ? "var(--accent)" : "transparent", color: selected ? "#fff" : "transparent" }} aria-hidden>
          <Check size={15} strokeWidth={3} />
        </span>
      )}
    </button>
  );
}

/** Long-press (500 ms) without blocking normal taps or scrolling. */
function useLongPress(fn?: () => void) {
  const timer = useRef<number | undefined>(undefined);
  const firedRef = useRef(false);
  const start = useRef<{ x: number; y: number } | null>(null);
  const clear = () => {
    window.clearTimeout(timer.current);
    timer.current = undefined;
  };
  return {
    fired: () => {
      const f = firedRef.current;
      firedRef.current = false;
      return f;
    },
    handlers: fn
      ? {
          onPointerDown: (e: React.PointerEvent) => {
            firedRef.current = false;
            start.current = { x: e.clientX, y: e.clientY };
            clear();
            timer.current = window.setTimeout(() => {
              firedRef.current = true;
              haptic.tap("medium");
              fn();
            }, 500);
          },
          onPointerMove: (e: React.PointerEvent) => {
            const s = start.current;
            if (s && Math.hypot(e.clientX - s.x, e.clientY - s.y) > 8) clear();
          },
          onPointerUp: clear,
          onPointerCancel: clear,
          onPointerLeave: clear,
          onContextMenu: (e: React.MouseEvent) => e.preventDefault(),
        }
      : {},
  };
}

/**
 * Native HTML5 playback of a signed, authorised file URL. Nothing loads until the user
 * taps play (preload="none" + poster), and the source is released on unmount so WebViews
 * free the decoder and network connection.
 */
export function VideoPlayer({
  src,
  poster,
  variant,
  width,
  height,
  onError,
}: {
  src: string;
  poster: string | null;
  variant: "original" | "preview";
  width: number | null;
  height: number | null;
  onError?: () => void;
}) {
  const ref = useRef<HTMLVideoElement>(null);
  const [started, setStarted] = useState(false);
  const [failed, setFailed] = useState(false);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    setStarted(false);
    setFailed(false);
  }, [src]);
  useEffect(() => {
    const v = ref.current;
    return () => {
      if (!v) return;
      v.pause();
      v.removeAttribute("src");
      v.load();
    };
  }, []);
  // Pause when the app goes to the background.
  useEffect(() => {
    const on = () => {
      if (document.visibilityState === "hidden") ref.current?.pause();
    };
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  const ratio = width && height ? `${width} / ${height}` : "9 / 16";
  if (failed)
    return (
      <div className="player detail-media" style={{ aspectRatio: ratio }}>
        <div className="player-fallback">
          <VideoOff size={28} />
          <div className="strong">This video can't play here</div>
          <div className="small" style={{ opacity: 0.75 }}>
            Your device doesn't support this file's format. You can still download it or send it to Telegram.
          </div>
        </div>
      </div>
    );
  return (
    <div className="player detail-media" style={{ aspectRatio: ratio }}>
      <span className="player-badge">
        <span className="pill on-media">{variant === "original" ? "Original" : "Preview"}</span>
      </span>
      <video
        ref={ref}
        src={started ? src : undefined}
        poster={poster ?? undefined}
        playsInline
        controls={started}
        preload="none"
        controlsList="nodownload noremoteplayback"
        disablePictureInPicture
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onError={() => {
          if (!started) return;
          setFailed(true);
          onError?.();
        }}
      />
      {!started && (
        <button
          type="button"
          className="play-btn"
          aria-label={`Play ${variant}`}
          onClick={() => {
            haptic.tap("light");
            setStarted(true);
            window.setTimeout(() => ref.current?.play().catch(() => {}), 0);
          }}
        >
          {playing ? <Pause size={28} /> : <Play size={28} fill="currentColor" style={{ marginLeft: 3 }} />}
        </button>
      )}
    </div>
  );
}
