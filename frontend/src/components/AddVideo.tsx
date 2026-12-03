import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ClipboardPaste, Copy, Link2, Loader } from "lucide-react";
import { useEffect, useState } from "react";
import { errorMessage, post } from "../lib/api";
import { useNav } from "../lib/nav";
import { keys } from "../lib/queries";
import { guardClose } from "../lib/telegram";
import { useToast } from "../lib/toast";
import type { InspectedLink, Job } from "../lib/types";
import { SheetFrame } from "./sheet";
import { Button, PlatformGlyph, Switch } from "./ui";

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function AddVideoSheet({ close, initial = "" }: { close: () => void; initial?: string }) {
  const [text, setText] = useState(initial);
  const [force, setForce] = useState(false);
  const debounced = useDebounced(text.trim(), 350);
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNav();
  const canPaste = typeof navigator.clipboard?.readText === "function";

  useEffect(() => {
    if (!text.trim()) return;
    guardClose(true);
    return () => guardClose(false);
  }, [text]);

  const inspect = useQuery({
    queryKey: ["inspect", debounced],
    queryFn: () => post<{ links: InspectedLink[]; rejected: string[] }>("api/links/inspect", { text: debounced }),
    enabled: debounced.length > 6,
    staleTime: 10_000,
    retry: false,
  });
  const links = debounced.length > 6 ? (inspect.data?.links ?? []) : [];
  const rejected = debounced.length > 6 ? (inspect.data?.rejected ?? []) : [];
  const anyDuplicate = links.some((l) => l.duplicate);
  const collectable = links.filter((l) => !l.unavailable);

  const submit = useMutation({
    mutationFn: () => post<{ jobs: Job[]; skipped: { url: string; job_id: number }[] }>("api/jobs", { text: text.trim(), force }),
    onSuccess: (res) => {
      void qc.invalidateQueries({ queryKey: keys.activity });
      void qc.invalidateQueries({ queryKey: keys.dashboard });
      void qc.invalidateQueries({ queryKey: keys.sync });
      const n = res.jobs.length;
      const msg = n
        ? `Collecting ${n === 1 ? "1 video" : `${n} videos`} in the background`
        : "Already downloading — nothing new to start";
      toast.success(msg, { label: "View", run: () => nav.switchTab("activity") });
      setText("");
      close();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  return (
    <SheetFrame
      title="Add video"
      onClose={close}
      footer={
        <Button
          variant="primary"
          block
          loading={submit.isPending}
          disabled={!text.trim() || (debounced === text.trim() && inspect.isSuccess && collectable.length === 0)}
          onClick={() => submit.mutate()}
        >
          {collectable.length > 1 ? `Collect ${collectable.length} videos` : "Collect video"}
        </Button>
      }
    >
      <label className="label" htmlFor="add-text">
        Paste a TikTok, Instagram, X (Twitter) or Reddit link — or a message containing several.
      </label>
      <textarea
        id="add-text"
        data-autofocus
        className="textarea"
        style={{ minHeight: 104 }}
        placeholder="https://…"
        value={text}
        maxLength={4000}
        inputMode="url"
        autoCapitalize="off"
        autoCorrect="off"
        spellCheck={false}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && text.trim()) submit.mutate();
        }}
      />
      {canPaste && !text && (
        <Button
          variant="tonal"
          size="sm"
          icon={ClipboardPaste}
          style={{ marginTop: 10 }}
          onClick={async () => {
            try {
              const t = await navigator.clipboard.readText();
              if (t) setText(t.slice(0, 4000));
              else toast.show("Clipboard is empty");
            } catch {
              toast.show("Paste isn't allowed here — long-press the field and paste.");
            }
          }}
        >
          Paste from clipboard
        </Button>
      )}

      <div style={{ marginTop: 14 }} aria-live="polite">
        {inspect.isFetching && links.length === 0 && (
          <div className="detect muted small">
            <Loader size={16} className="spin" style={{ border: 0, width: 16, height: 16 }} /> Checking link…
          </div>
        )}
        {links.map((l) => (
          <div className="detect" key={l.url}>
            <span className="plat-ico">
              <PlatformGlyph platform={l.platform} size={17} />
            </span>
            <div className="grow">
              <div className="strong" style={{ fontSize: 14.5 }}>
                {l.platform_name}
              </div>
              <div className="faint tiny ellipsis">{l.url}</div>
              {l.duplicate && (
                <button
                  type="button"
                  className="small"
                  style={{ color: "var(--warn)", marginTop: 4, textAlign: "left" }}
                  onClick={() => {
                    close();
                    nav.push({ name: "media", id: l.duplicate!.id });
                  }}
                >
                  <Copy size={12} style={{ verticalAlign: -1 }} /> Already in your library (#{l.duplicate.id}) — open
                </button>
              )}
              {l.in_flight_job && <div className="small muted" style={{ marginTop: 4 }}>Already downloading</div>}
              {l.unavailable && (
                <div className="small" style={{ color: "var(--warn)", marginTop: 4 }}>
                  {l.unavailable}
                </div>
              )}
            </div>
          </div>
        ))}
        {debounced.length > 6 && inspect.isSuccess && links.length === 0 && (
          <div className="detect">
            <span className="plat-ico">
              <Link2 size={17} />
            </span>
            <div className="grow small muted">
              {rejected.length ? "That link isn't a supported video link." : "No supported link found yet."} Supported: TikTok, Instagram Reels/posts, X (Twitter) posts and Reddit videos.
            </div>
          </div>
        )}
        {anyDuplicate && (
          <div className="row gap-12" style={{ marginTop: 12, padding: "4px 4px" }}>
            <div className="grow small">
              <div className="strong">Download duplicates anyway</div>
              <div className="muted tiny">Off: known videos are skipped, as in the bot.</div>
            </div>
            <Switch checked={force} onChange={setForce} label="Download duplicates anyway" />
          </div>
        )}
      </div>
      <p className="faint tiny" style={{ marginTop: 14 }}>
        Downloads keep running if you close the app. You'll find progress in Activity.
      </p>
    </SheetFrame>
  );
}

export function useAddVideo() {
  const nav = useNav();
  return (initial?: string) => nav.openSheet((close) => <AddVideoSheet close={close} initial={initial} />);
}
