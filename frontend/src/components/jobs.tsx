import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, Copy, Download, ExternalLink, RotateCw, X } from "lucide-react";
import { errorMessage, get, post } from "../lib/api";
import { relative } from "../lib/format";
import { useNav } from "../lib/nav";
import { keys } from "../lib/queries";
import { openExternal } from "../lib/telegram";
import { useToast } from "../lib/toast";
import type { Job } from "../lib/types";
import { SheetFrame } from "./sheet";
import { Button, IconButton, PlatformGlyph, Progress, Spinner } from "./ui";

function jobTone(job: Job): string {
  if (job.active) return "active";
  if (job.status === "FAILED") return "failed";
  if (job.status === "DUPLICATE") return "dup";
  if (job.status === "DONE") return "done";
  return "";
}

/** One download. With ``onDismiss`` (finished jobs in Activity) it gets a dismiss button. */
export function JobRow({ job, onOpen, onDismiss }: { job: Job; onOpen?: () => void; onDismiss?: () => void }) {
  const tone = jobTone(job);
  const pct = job.progress != null ? Math.round(job.progress * 100) : null;
  const label = `${job.platform_name} job ${job.stage}`;
  if (onDismiss)
    return (
      <div className="job has-dismiss">
        <button type="button" className="job-main" onClick={onOpen} aria-label={label}>
          <JobBody job={job} tone={tone} pct={pct} />
        </button>
        <IconButton icon={X} size="sm" label={`Dismiss ${job.platform_name} download`} className="row-dismiss" onClick={onDismiss} />
      </div>
    );
  return (
    <button type="button" className="job" onClick={onOpen} aria-label={label}>
      <JobBody job={job} tone={tone} pct={pct} />
    </button>
  );
}

function JobBody({ job, tone, pct }: { job: Job; tone: string; pct: number | null }) {
  return (
    <>
      <span className={`job-ico ${tone}`}>
        {job.active ? (
          <PlatformGlyph platform={job.platform ?? ""} size={18} />
        ) : job.status === "FAILED" ? (
          <CircleAlert size={19} />
        ) : job.status === "DONE" ? (
          <CircleCheck size={19} />
        ) : (
          <Copy size={18} />
        )}
      </span>
      <span className="grow">
        <span className="job-title">
          <span>{job.platform_name}</span>
          <span className="faint small" style={{ fontWeight: 500 }}>
            · {job.active ? job.stage : relative(job.finished_at ?? job.updated_at)}
          </span>
          {job.active && pct != null && (
            <span className="num small muted" style={{ marginLeft: "auto" }}>
              {pct}%
            </span>
          )}
        </span>
        <span className="job-url ellipsis" style={{ display: "block" }}>
          {job.url ?? "Link"}
        </span>
        {job.active && (
          <span style={{ display: "block", marginTop: 8 }}>
            <Progress value={job.status === "DOWNLOADING" ? job.progress : null} label={`${job.stage} progress`} />
          </span>
        )}
        {job.status === "FAILED" && job.error_message && (
          <span className="job-error clamp-2">
            {job.error_message}
          </span>
        )}
        {job.status === "DUPLICATE" && (
          <span className="job-error" style={{ display: "block" }}>
            Already in your library{job.duplicate_of ? ` (#${job.duplicate_of})` : ""}.
          </span>
        )}
      </span>
    </>
  );
}

/** Job details: progress, a concise error, retry/dismiss and a collapsible technical log. */
export function JobSheet({ id, close }: { id: number; close: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNav();
  const q = useQuery({
    queryKey: keys.job(id),
    queryFn: () => get<Job>(`api/jobs/${id}`),
    refetchInterval: (query) => (query.state.data?.active ? 1500 : false),
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: keys.activity });
    void qc.invalidateQueries({ queryKey: keys.dashboard });
    void qc.invalidateQueries({ queryKey: keys.job(id) });
  };
  const retry = useMutation({
    mutationFn: (force: boolean) => post<Job>(`api/jobs/${id}/retry`, { force }),
    onSuccess: () => {
      toast.success("Retrying the download");
      refresh();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const dismiss = useMutation({
    mutationFn: () => post(`api/jobs/${id}/dismiss`),
    onSuccess: () => {
      toast.show("Dismissed");
      refresh();
      close();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const job = q.data;
  return (
    <SheetFrame title={job ? `${job.platform_name} download` : "Download"} onClose={close}>
      {!job ? (
        <div className="row" style={{ justifyContent: "center", padding: 32 }}>
          {q.isError ? <span className="muted">{errorMessage(q.error)}</span> : <Spinner large />}
        </div>
      ) : (
        <div className="stack gap-12">
          <div className="card card-pad stack gap-8">
            <div className="row gap-8">
              <span className={`pill ${job.status === "FAILED" ? "failed" : job.status === "DONE" ? "ok" : job.active ? "queued" : "warn"}`}>{job.stage}</span>
              <span className="faint small">
                Attempt {job.attempts || 1} · {relative(job.updated_at)}
              </span>
            </div>
            {job.url && (
              <button type="button" className="row gap-6 small" style={{ color: "var(--accent-text)", textAlign: "left", wordBreak: "break-all" }} onClick={() => openExternal(job.url!)}>
                <ExternalLink size={14} style={{ flex: "none" }} />
                {job.url}
              </button>
            )}
            {job.active && <Progress value={job.status === "DOWNLOADING" ? job.progress : null} label="Progress" />}
            {job.active && job.progress == null && <span className="faint small">Progress isn't reported for this stage.</span>}
            {job.error_message && <p style={{ fontSize: 14.5 }}>{job.error_message}</p>}
            {job.status === "DUPLICATE" && <p style={{ fontSize: 14.5 }}>This video is already in your library, so it wasn't downloaded again.</p>}
          </div>
          <div className="stack gap-8">
            {job.media_id && (
              <Button variant="tonal" block onClick={() => { close(); nav.push({ name: "media", id: job.media_id! }); }}>
                Open video
              </Button>
            )}
            {job.status === "DUPLICATE" && job.duplicate_of && (
              <Button variant="tonal" block onClick={() => { close(); nav.push({ name: "media", id: job.duplicate_of! }); }}>
                Open existing video
              </Button>
            )}
            {job.status === "FAILED" && (
              <Button variant="primary" block icon={RotateCw} loading={retry.isPending} onClick={() => retry.mutate(false)}>
                Retry
              </Button>
            )}
            {job.status === "DUPLICATE" && (
              <Button variant="secondary" block icon={Download} loading={retry.isPending} onClick={() => retry.mutate(true)}>
                Download anyway
              </Button>
            )}
            {!job.active && job.status !== "DISMISSED" && job.status !== "DONE" && (
              <Button variant="ghost" block icon={X} loading={dismiss.isPending} onClick={() => dismiss.mutate()}>
                Dismiss
              </Button>
            )}
          </div>
          {job.error_detail && (
            <details>
              <summary className="small muted" style={{ cursor: "pointer", padding: "6px 2px" }}>
                Technical details
              </summary>
              <pre className="code">{job.error_detail}</pre>
            </details>
          )}
        </div>
      )}
    </SheetFrame>
  );
}

export function useJobSheet() {
  const nav = useNav();
  return (id: number) => nav.openSheet((close) => <JobSheet id={id} close={close} />);
}
