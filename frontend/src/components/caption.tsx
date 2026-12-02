import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Eraser, Hash, RotateCcw, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { errorMessage, post } from "../lib/api";
import { useNav } from "../lib/nav";
import { invalidateMedia, keys, useCaptionSave, useCaptions } from "../lib/queries";
import { guardClose } from "../lib/telegram";
import { useToast } from "../lib/toast";
import type { MediaDetail } from "../lib/types";
import { SheetFrame, useConfirm } from "./sheet";
import { Button } from "./ui";

export const IG_LIMIT = 2200;

export function Counter({ n, limit = IG_LIMIT }: { n: number; limit?: number }) {
  const cls = n > limit ? "counter over" : n > limit * 0.9 ? "counter warn" : "counter";
  return (
    <span className={cls} aria-live="polite">
      {n.toLocaleString()} / {limit.toLocaleString()}
    </span>
  );
}

/** Edit a video's caption. Unsaved edits trigger Telegram's closing confirmation. */
export function CaptionEditor({ item, close }: { item: MediaDetail; close: () => void }) {
  const [text, setText] = useState(item.caption);
  const dirty = text !== item.caption;
  const save = useCaptionSave(item.id);
  const toast = useToast();
  const qc = useQueryClient();
  const confirm = useConfirm();
  const captions = useCaptions();

  useEffect(() => {
    if (!dirty) return;
    guardClose(true);
    return () => guardClose(false);
  }, [dirty]);

  const apply = useMutation({
    mutationFn: (body: Record<string, unknown>) => post<MediaDetail>(`api/media/${item.id}/caption/apply`, body),
    onSuccess: (data) => {
      qc.setQueryData(keys.detail(item.id), data);
      invalidateMedia(qc);
      setText(data.caption);
      toast.success("Caption updated");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  const guard = async (fn: () => void) => {
    if (dirty && !(await confirm({ title: "Discard your edits?", text: "This replaces the text you typed.", confirm: "Replace", danger: true }))) return;
    fn();
  };

  return (
    <SheetFrame
      title="Edit caption"
      onClose={close}
      footer={
        <div className="btn-row">
          <Button variant="secondary" onClick={close}>
            Cancel
          </Button>
          <Button
            variant="primary"
            disabled={!dirty || text.length > 4000}
            loading={save.isPending}
            onClick={() =>
              save.mutate(text, {
                onSuccess: () => {
                  toast.success("Caption saved");
                  close();
                },
                onError: (e) => toast.error(errorMessage(e)),
              })
            }
          >
            Save
          </Button>
        </div>
      }
    >
      <textarea
        className="textarea"
        data-autofocus
        style={{ minHeight: 190 }}
        value={text}
        maxLength={4000}
        onChange={(e) => setText(e.target.value)}
        aria-label="Caption"
      />
      <div className="row" style={{ justifyContent: "space-between", margin: "6px 4px 0" }}>
        <span className="faint tiny">Instagram allows up to 2,200 characters.</span>
        <Counter n={text.length} />
      </div>

      <h3 className="section-label" style={{ marginTop: 18 }}>Quick changes</h3>
      <div className="row gap-8" style={{ flexWrap: "wrap" }}>
        {item.original_caption && (
          <Button size="sm" variant="secondary" icon={RotateCcw} disabled={apply.isPending} onClick={() => guard(() => apply.mutate({ source: "original" }))}>
            Use original
          </Button>
        )}
        <Button size="sm" variant="secondary" icon={Eraser} disabled={apply.isPending || !item.caption} onClick={() => guard(() => apply.mutate({ source: "clear" }))}>
          Clear
        </Button>
      </div>
      {captions.data && captions.data.presets.length > 0 && (
        <>
          <h3 className="section-label" style={{ marginTop: 18 }}>Apply a preset</h3>
          <div className="row gap-8" style={{ flexWrap: "wrap" }}>
            {captions.data.presets.map((p) => (
              <Button key={p.id} size="sm" variant="tonal" icon={Sparkles} disabled={apply.isPending} onClick={() => guard(() => apply.mutate({ preset_id: p.id }))}>
                {p.name}
              </Button>
            ))}
          </div>
        </>
      )}
      {captions.data && captions.data.groups.length > 0 && (
        <>
          <h3 className="section-label" style={{ marginTop: 18 }}>Add hashtags</h3>
          <div className="row gap-8" style={{ flexWrap: "wrap" }}>
            {captions.data.groups.map((g) => (
              <Button key={g.id} size="sm" variant="tonal" icon={Hash} disabled={apply.isPending} onClick={() => guard(() => apply.mutate({ group_id: g.id }))}>
                {g.name}
              </Button>
            ))}
          </div>
        </>
      )}
      <div style={{ height: 6 }} />
    </SheetFrame>
  );
}

export function useCaptionEditor() {
  const nav = useNav();
  return (item: MediaDetail) => nav.openSheet((close) => <CaptionEditor item={item} close={close} />);
}
