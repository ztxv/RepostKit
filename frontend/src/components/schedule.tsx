import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CalendarX2 } from "lucide-react";
import { useState } from "react";
import { errorMessage, put } from "../lib/api";
import { dateTime, toLocalInput } from "../lib/format";
import { useNav } from "../lib/nav";
import { invalidateMedia, keys } from "../lib/queries";
import { useToast } from "../lib/toast";
import type { MediaDetail } from "../lib/types";
import { SheetFrame } from "./sheet";
import { Button } from "./ui";

const QUICK = [
  { label: "In 1 hour", text: "+1h" },
  { label: "In 3 hours", text: "+3h" },
  { label: "This evening", text: "19:00" },
  { label: "Tomorrow 9:00", text: "tomorrow 09:00" },
  { label: "Tomorrow 18:00", text: "tomorrow 18:00" },
  { label: "In 2 days", text: "+2d" },
];

/** Pick a reminder time. Times are interpreted server-side in the owner's timezone. */
export function ScheduleSheet({ id, current, timezone, close }: { id: number; current: string | null; timezone: string; close: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [custom, setCustom] = useState(() => toLocalInput(new Date(Date.now() + 2 * 3600_000)));
  const m = useMutation({
    mutationFn: (body: { text?: string; at?: null }) => put<MediaDetail>(`api/queue/${id}/schedule`, body),
    onSuccess: (data) => {
      qc.setQueryData(keys.detail(id), data);
      invalidateMedia(qc, id);
      toast.success(data.scheduled_at ? `Reminder set for ${dateTime(data.scheduled_at)}` : "Schedule cleared");
      close();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <SheetFrame title={current ? "Change schedule" : "Schedule reminder"} onClose={close}>
      <p className="muted small" style={{ margin: "0 4px 14px" }}>
        RepostKit reminds you in Telegram when it's time to post. A reminder never publishes anything.
        {current && (
          <>
            {" "}
            Currently: <b>{dateTime(current)}</b>.
          </>
        )}
      </p>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
        {QUICK.map((qk) => (
          <Button key={qk.text} variant="secondary" disabled={m.isPending} onClick={() => m.mutate({ text: qk.text })}>
            {qk.label}
          </Button>
        ))}
      </div>
      <h3 className="section-label" style={{ marginTop: 20 }}>Pick a time</h3>
      <div className="row gap-8">
        <input
          type="datetime-local"
          className="input grow"
          value={custom}
          onChange={(e) => setCustom(e.target.value)}
          aria-label="Reminder date and time"
        />
        <Button variant="primary" disabled={!custom || m.isPending} loading={m.isPending} onClick={() => m.mutate({ text: custom.replace("T", " ") })}>
          Set
        </Button>
      </div>
      <p className="faint tiny" style={{ margin: "8px 4px 0" }}>
        Times are in {timezone.replace(/_/g, " ")} (change it in Settings → Content).
      </p>
      {current && (
        <Button variant="ghost" block icon={CalendarX2} style={{ marginTop: 14 }} disabled={m.isPending} onClick={() => m.mutate({ at: null })}>
          Clear schedule
        </Button>
      )}
    </SheetFrame>
  );
}

export function useSchedule() {
  const nav = useNav();
  return (id: number, current: string | null, timezone: string) =>
    nav.openSheet((close) => <ScheduleSheet id={id} current={current} timezone={timezone} close={close} />);
}
