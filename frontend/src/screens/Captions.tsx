import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Hash, Plus, Sparkles, Star, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Counter } from "../components/caption";
import { SheetFrame, useConfirm, usePicker } from "../components/sheet";
import { Button, Cell, EmptyState, ErrorState, Group, ListSkeleton, Screen, Spinner } from "../components/ui";
import { del, errorMessage, patch, post, put } from "../lib/api";
import { useNav } from "../lib/nav";
import { keys, useCaptions } from "../lib/queries";
import { guardClose } from "../lib/telegram";
import { useToast } from "../lib/toast";
import type { CaptionsData, HashtagGroup, Preset } from "../lib/types";

export function CaptionsScreen({ enter }: { enter?: string }) {
  const q = useCaptions();
  const nav = useNav();
  const qc = useQueryClient();
  const toast = useToast();
  const pick = usePicker();
  const defaults = useMutation({
    mutationFn: (body: Record<string, unknown>) => put<CaptionsData>("api/captions/defaults", body),
    onSuccess: (data) => {
      qc.setQueryData(keys.captions, data);
      void qc.invalidateQueries({ queryKey: keys.settings });
      toast.success("Saved");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const d = q.data;
  const editPreset = (p?: Preset) => nav.openSheet((close) => <PresetSheet preset={p} close={close} variables={d?.variables ?? []} />);
  const editGroup = (g?: HashtagGroup) => nav.openSheet((close) => <GroupSheet group={g} close={close} />);
  return (
    <Screen title="Captions & hashtags" enter={enter}>
      {q.isError && !d ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !d ? (
        <div className="section">
          <ListSkeleton thumb={false} count={4} />
        </div>
      ) : (
        <>
          <Group label="New videos" foot="Which preset fills the caption of newly collected videos. The default hashtag group is appended automatically.">
            <Cell
              icon={Sparkles}
              title="Caption preset"
              value={d.caption_modes.find((m) => m.key === d.caption_mode)?.label}
              chevron
              onClick={() =>
                pick(
                  "Caption for new videos",
                  d.caption_modes.map((m) => ({ value: m.key, label: m.label })),
                  d.caption_mode,
                  (v) => defaults.mutate({ caption_mode: v }),
                )
              }
            />
            <Cell
              icon={Star}
              title="Default preset"
              value={d.presets.find((p) => p.is_default)?.name ?? "None"}
              chevron
              onClick={() =>
                pick(
                  "Default preset",
                  [{ value: 0, label: "None" }, ...d.presets.map((p) => ({ value: p.id, label: p.name }))],
                  d.presets.find((p) => p.is_default)?.id ?? 0,
                  (v) => defaults.mutate({ default_preset_id: v || null }),
                )
              }
            />
            <Cell
              icon={Hash}
              title="Default hashtags"
              value={d.groups.find((g) => g.is_default)?.name ?? "None"}
              chevron
              onClick={() =>
                pick(
                  "Default hashtag group",
                  [{ value: 0, label: "None" }, ...d.groups.map((g) => ({ value: g.id, label: g.name }))],
                  d.groups.find((g) => g.is_default)?.id ?? 0,
                  (v) => defaults.mutate({ default_hashtag_group_id: v || null }),
                )
              }
            />
          </Group>

          <div className="section">
            <div className="section-head">
              <h2 className="section-label" style={{ margin: "0 4px" }}>Presets</h2>
              <Button size="sm" variant="tonal" icon={Plus} onClick={() => editPreset()}>
                New
              </Button>
            </div>
            {d.presets.length === 0 ? (
              <div className="card">
                <EmptyState icon={Sparkles} title="No presets" text="A preset is a caption template, e.g. “{original_caption} — via @{creator}”." />
              </div>
            ) : (
              <div className="group">
                {d.presets.map((p) => (
                  <Cell key={p.id} title={<>{p.name} {p.is_default && <span className="pill queued" style={{ marginLeft: 6, height: 20 }}>Default</span>}</>} sub={<span className="clamp-2">{p.template}</span>} chevron onClick={() => editPreset(p)} />
                ))}
              </div>
            )}
          </div>

          <div className="section">
            <div className="section-head">
              <h2 className="section-label" style={{ margin: "0 4px" }}>Hashtag groups</h2>
              <Button size="sm" variant="tonal" icon={Plus} onClick={() => editGroup()}>
                New
              </Button>
            </div>
            {d.groups.length === 0 ? (
              <div className="card">
                <EmptyState icon={Hash} title="No hashtag groups" text="Save sets of hashtags to add to captions with one tap." />
              </div>
            ) : (
              <div className="group">
                {d.groups.map((g) => (
                  <Cell key={g.id} title={<>{g.name} {g.is_default && <span className="pill queued" style={{ marginLeft: 6, height: 20 }}>Default</span>}</>} sub={<span className="clamp-2">{g.tags}</span>} chevron onClick={() => editGroup(g)} />
                ))}
              </div>
            )}
          </div>
        </>
      )}
    </Screen>
  );
}

function useDirtyGuard(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return;
    guardClose(true);
    return () => guardClose(false);
  }, [dirty]);
}

function PresetSheet({ preset, close, variables }: { preset?: Preset; close: () => void; variables: string[] }) {
  const [name, setName] = useState(preset?.name ?? "");
  const [template, setTemplate] = useState(preset?.template ?? "");
  const [debounced, setDebounced] = useState(template);
  const qc = useQueryClient();
  const toast = useToast();
  const confirm = useConfirm();
  useDirtyGuard(name !== (preset?.name ?? "") || template !== (preset?.template ?? ""));
  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(template), 300);
    return () => window.clearTimeout(t);
  }, [template]);
  const preview = useQuery({
    queryKey: ["caption-preview", debounced],
    queryFn: () => post<{ rendered: string; source: { kind: string; media_id: number | null } | string; length: number }>("api/captions/preview", { template: debounced }),
    enabled: debounced.trim().length > 0,
    placeholderData: (prev) => prev,
  });
  const save = useMutation({
    mutationFn: () => (preset ? patch(`api/captions/presets/${preset.id}`, { name, template }) : post("api/captions/presets", { name, template })),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.captions });
      toast.success(preset ? "Preset saved" : "Preset created");
      close();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => del(`api/captions/presets/${preset!.id}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.captions });
      toast.success("Preset deleted");
      close();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const insert = (v: string) => setTemplate((t) => `${t}{${v}}`);
  const src = preview.data?.source;
  return (
    <SheetFrame
      title={preset ? "Edit preset" : "New preset"}
      onClose={close}
      footer={
        <div className="btn-row">
          {preset && (
            <Button
              variant="danger"
              icon={Trash2}
              loading={remove.isPending}
              style={{ flex: "0 0 auto" }}
              aria-label="Delete preset"
              onClick={async () => {
                if (await confirm({ title: `Delete “${preset.name}”?`, text: "Captions already written with it are not changed.", confirm: "Delete", danger: true })) remove.mutate();
              }}
            />
          )}
          <Button variant="primary" disabled={!name.trim() || !template.trim()} loading={save.isPending} onClick={() => save.mutate()}>
            Save
          </Button>
        </div>
      }
    >
      <label className="label" htmlFor="preset-name">Name</label>
      <input id="preset-name" className="input" data-autofocus value={name} maxLength={40} onChange={(e) => setName(e.target.value)} placeholder="e.g. Credit creator" />
      <label className="label" htmlFor="preset-template" style={{ marginTop: 14 }}>Template</label>
      <textarea id="preset-template" className="textarea" value={template} maxLength={2000} onChange={(e) => setTemplate(e.target.value)} placeholder="{original_caption}&#10;&#10;🎥 @{creator}" />
      <div className="row gap-6" style={{ flexWrap: "wrap", marginTop: 8 }}>
        {variables.map((v) => (
          <button key={v} type="button" className="chip" style={{ height: 30, fontFamily: "var(--mono)", fontSize: 12 }} onClick={() => insert(v)}>
            {`{${v}}`}
          </button>
        ))}
      </div>
      <div className="row" style={{ justifyContent: "space-between", margin: "16px 4px 6px" }}>
        <span className="section-label" style={{ margin: 0 }}>Preview</span>
        {preview.isFetching ? <Spinner /> : preview.data && <Counter n={preview.data.length} />}
      </div>
      <div className="card card-pad pre small" style={{ minHeight: 60 }}>
        {preview.data?.rendered || <span className="faint">The rendered caption appears here.</span>}
      </div>
      {typeof src === "object" && src && (
        <p className="faint tiny" style={{ margin: "6px 4px 0" }}>
          {src.kind === "video" ? `Using details from video #${src.media_id}.` : "Using sample details (no videos yet)."}
        </p>
      )}
    </SheetFrame>
  );
}

function GroupSheet({ group, close }: { group?: HashtagGroup; close: () => void }) {
  const [name, setName] = useState(group?.name ?? "");
  const [tags, setTags] = useState(group?.tags ?? "");
  const qc = useQueryClient();
  const toast = useToast();
  const confirm = useConfirm();
  useDirtyGuard(name !== (group?.name ?? "") || tags !== (group?.tags ?? ""));
  const count = tags.split(/[\s,]+/).filter(Boolean).length;
  const save = useMutation({
    mutationFn: () => (group ? patch(`api/captions/groups/${group.id}`, { name, tags }) : post("api/captions/groups", { name, tags })),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.captions });
      toast.success(group ? "Hashtags saved" : "Hashtag group created");
      close();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => del(`api/captions/groups/${group!.id}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.captions });
      toast.success("Hashtag group deleted");
      close();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <SheetFrame
      title={group ? "Edit hashtags" : "New hashtag group"}
      onClose={close}
      footer={
        <div className="btn-row">
          {group && (
            <Button
              variant="danger"
              icon={Trash2}
              loading={remove.isPending}
              style={{ flex: "0 0 auto" }}
              aria-label="Delete hashtag group"
              onClick={async () => {
                if (await confirm({ title: `Delete “${group.name}”?`, confirm: "Delete", danger: true })) remove.mutate();
              }}
            />
          )}
          <Button variant="primary" disabled={!name.trim() || !tags.trim()} loading={save.isPending} onClick={() => save.mutate()}>
            Save
          </Button>
        </div>
      }
    >
      <label className="label" htmlFor="group-name">Name</label>
      <input id="group-name" className="input" data-autofocus value={name} maxLength={40} onChange={(e) => setName(e.target.value)} placeholder="e.g. Memes" />
      <label className="label" htmlFor="group-tags" style={{ marginTop: 14 }}>Hashtags</label>
      <textarea id="group-tags" className="textarea" value={tags} maxLength={4000} onChange={(e) => setTags(e.target.value)} placeholder="#memes #funny #reels" autoCapitalize="off" spellCheck={false} />
      <div className="row" style={{ justifyContent: "space-between", margin: "6px 4px 0" }}>
        <span className="faint tiny">Separate with spaces. Instagram allows 30 per post.</span>
        <span className={`counter${count > 30 ? " over" : ""}`}>{count} / 30</span>
      </div>
    </SheetFrame>
  );
}
