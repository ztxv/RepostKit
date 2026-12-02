import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, ExternalLink, RefreshCw, Send, TriangleAlert } from "lucide-react";
import { errorMessage, post } from "../lib/api";
import { connectionTone, dateTime } from "../lib/format";
import { useNav } from "../lib/nav";
import { invalidateMedia, keys, usePublishInfo } from "../lib/queries";
import { openExternal } from "../lib/telegram";
import { useToast } from "../lib/toast";
import type { Publication } from "../lib/types";
import { Counter } from "./caption";
import { SheetFrame } from "./sheet";
import { Button, Spinner } from "./ui";

/**
 * Manual Instagram publishing through the backend's existing Graph API integration.
 * The app never reports success on its own: it shows the publication record the backend
 * keeps (running → published / failed / uncertain).
 */
export function PublishSheet({ id, close }: { id: number; close: () => void }) {
  const info = usePublishInfo(id, true);
  const qc = useQueryClient();
  const toast = useToast();
  const start = useMutation({
    mutationFn: () => post<{ publication: Publication }>(`api/media/${id}/publish`),
    onSuccess: () => {
      invalidateMedia(qc, id);
      void qc.invalidateQueries({ queryKey: keys.publish(id) });
      toast.show("Publishing started — status updates on the video page");
      close();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const d = info.data;
  const problems = d?.plan?.problems ?? [];
  return (
    <SheetFrame
      title="Publish to Instagram"
      onClose={close}
      footer={
        d && (
          <Button variant="primary" block icon={Send} loading={start.isPending} disabled={!d.configured || problems.length > 0 || !!d.publication?.is_open} onClick={() => start.mutate()}>
            Publish as Reel
          </Button>
        )
      }
    >
      {!d ? (
        <div className="row" style={{ justifyContent: "center", padding: 30 }}>
          {info.isError ? <span className="muted">{errorMessage(info.error)}</span> : <Spinner large />}
        </div>
      ) : (
        <div className="stack gap-12">
          <div className="card card-pad">
            <div className="row gap-8">
              <span className={`pill ${connectionTone(d.connection.state)}`}>{d.connection.label}</span>
              {d.connection.account_name && <span className="small muted">@{d.connection.account_name}</span>}
            </div>
            {d.connection.detail && <p className="small muted" style={{ marginTop: 8 }}>{d.connection.detail}</p>}
          </div>
          {problems.map((p) => (
            <div className="banner error" key={p}>
              <CircleAlert size={18} />
              <span className="grow">{p}</span>
            </div>
          ))}
          {[...(d.plan?.warnings ?? []), ...d.connection.warnings].map((w) => (
            <div className="banner warn" key={w}>
              <TriangleAlert size={18} />
              <span className="grow">{w}</span>
            </div>
          ))}
          <div>
            <div className="row" style={{ justifyContent: "space-between", margin: "0 4px 6px" }}>
              <span className="section-label" style={{ margin: 0 }}>Caption</span>
              <Counter n={d.caption.length} />
            </div>
            <div className="card card-pad pre small" style={{ maxHeight: 180, overflowY: "auto" }}>
              {d.caption || <span className="faint">No caption</span>}
            </div>
          </div>
          <p className="faint tiny" style={{ margin: "0 4px" }}>
            This posts the video to your connected Instagram account now. RepostKit reports the result Instagram returns — it never assumes success.
          </p>
        </div>
      )}
    </SheetFrame>
  );
}

export function usePublishSheet() {
  const nav = useNav();
  return (id: number) => nav.openSheet((close) => <PublishSheet id={id} close={close} />);
}

const PUB_LABEL: Record<string, { label: string; cls: string }> = {
  PUBLISHED: { label: "Published on Instagram", cls: "ok" },
  FAILED: { label: "Publishing failed", cls: "failed" },
  UNCERTAIN: { label: "Result unconfirmed", cls: "warn" },
};

export function PublicationCard({ pub, mediaId }: { pub: Publication; mediaId: number }) {
  const qc = useQueryClient();
  const toast = useToast();
  const reconcile = useMutation({
    mutationFn: () => post<{ publication: Publication }>(`api/publications/${pub.id}/reconcile`, {}),
    onSuccess: () => invalidateMedia(qc, mediaId),
    onError: (e) => toast.error(errorMessage(e)),
  });
  const meta = PUB_LABEL[pub.status] ?? { label: pub.is_open ? "Publishing…" : pub.status, cls: "queued" };
  return (
    <div className="card card-pad stack gap-8">
      <div className="row gap-8">
        <span className={`pill ${meta.cls}`}>
          {pub.is_open && pub.status !== "UNCERTAIN" && <span className="spin" style={{ width: 11, height: 11, borderWidth: 1.5 }} />}
          {meta.label}
        </span>
        <span className="faint small">{dateTime(pub.published_at ?? pub.updated_at)}</span>
      </div>
      {pub.account_name && <span className="small muted">Account: @{pub.account_name}</span>}
      {pub.error_message && <p className="small">{pub.error_message}</p>}
      {pub.status === "UNCERTAIN" && (
        <p className="small muted">Instagram didn't confirm the result. Check again before retrying so the video isn't posted twice.</p>
      )}
      <div className="row gap-8">
        {pub.permalink && (
          <Button size="sm" variant="tonal" icon={ExternalLink} onClick={() => openExternal(pub.permalink!)}>
            View post
          </Button>
        )}
        {pub.is_open && (
          <Button size="sm" variant="secondary" icon={RefreshCw} loading={reconcile.isPending} onClick={() => reconcile.mutate()}>
            Check status
          </Button>
        )}
      </div>
    </div>
  );
}
