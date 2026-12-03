import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowDownWideNarrow,
  Ban,
  CheckCheck,
  Film,
  LayoutGrid,
  List,
  ListPlus,
  Plus,
  Search,
  SlidersHorizontal,
  ThumbsUp,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useAddVideo } from "../components/AddVideo";
import { MediaCard, MediaRow } from "../components/media";
import { SheetFrame, useConfirm } from "../components/sheet";
import { Button, EmptyState, ErrorState, GridSkeleton, IconButton, ListSkeleton, PlatformGlyph, Screen, Segmented, Spinner } from "../components/ui";
import { errorMessage, post } from "../lib/api";
import { plural } from "../lib/format";
import { useNav } from "../lib/nav";
import { invalidateMedia, useDashboard, useLibrary, useSettingsMutation, type LibraryFilter } from "../lib/queries";
import { createStore } from "../lib/store";
import { haptic } from "../lib/telegram";
import { useToast } from "../lib/toast";
import type { Bootstrap } from "../lib/types";

const STATUSES: { value: string; label: string; count?: keyof ReturnType<typeof countsOf> }[] = [
  { value: "active", label: "All", count: "library" },
  { value: "pending", label: "To review", count: "pending" },
  { value: "approved", label: "Approved", count: "approved" },
  { value: "queued", label: "Queued", count: "queued" },
  { value: "published", label: "Published", count: "published" },
  { value: "saved", label: "Saved", count: "saved" },
  { value: "rejected", label: "Rejected", count: "rejected" },
  { value: "discarded", label: "Discarded" },
];
function countsOf(c: Record<string, number>) {
  return c as { library: number; pending: number; approved: number; queued: number; published: number; saved: number; rejected: number };
}

const filterStore = createStore<LibraryFilter>({ status: "active", platform: "all", q: "", sort: "new" });
export function setLibraryPreset(status: string) {
  filterStore.set((f) => ({ ...f, status, q: "" }));
}

const BULK: Record<string, { label: string; verb: string; icon: typeof ThumbsUp; danger?: boolean; text: string }> = {
  approve: { label: "Approve", verb: "approved", icon: ThumbsUp, text: "Pending videos will be marked as approved. Others are skipped." },
  queue: { label: "Queue", verb: "added to the queue", icon: ListPlus, text: "Pending and approved videos will be added to the end of the queue. Others are skipped." },
  reject: { label: "Reject", verb: "rejected", icon: Ban, text: "Pending videos will be rejected. Files are kept and you can restore them later." },
  discard: { label: "Discard", verb: "discarded", icon: Trash2, danger: true, text: "Discarding deletes the video files from this machine. The record stays, so the same link won't be collected again. This can't be undone." },
};

export function Library({ boot, enter }: { boot: Bootstrap; enter?: string }) {
  const filter = filterStore.use();
  const [search, setSearch] = useState(filter.q);
  const [searching, setSearching] = useState(!!filter.q);
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const view = boot.settings.library_view;
  const setView = useSettingsMutation();
  const nav = useNav();
  const add = useAddVideo();
  const confirm = useConfirm();
  const toast = useToast();
  const qc = useQueryClient();
  const dash = useDashboard();
  const q = useLibrary(filter);
  const items = useMemo(() => q.data?.pages.flatMap((p) => p.items) ?? [], [q.data]);
  const total = q.data?.pages[0]?.total;
  const [bulkBusy, setBulkBusy] = useState(false);

  // Debounced search.
  useEffect(() => {
    const t = window.setTimeout(() => filterStore.set((f) => (f.q === search.trim() ? f : { ...f, q: search.trim() })), 300);
    return () => window.clearTimeout(t);
  }, [search]);
  useEffect(() => {
    if (filter.q !== search.trim()) setSearch(filter.q);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filter.q]);
  useEffect(() => {
    setSelected(new Set());
  }, [filter.status, filter.platform, filter.q]);

  const toggle = (id: number) =>
    setSelected((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  const startSelect = (id?: number) => {
    setSelecting(true);
    if (id !== undefined) setSelected(new Set([id]));
  };
  const endSelect = () => {
    setSelecting(false);
    setSelected(new Set());
  };

  const runBulk = async (action: string) => {
    const meta = BULK[action];
    const ids = [...selected];
    const ok = await confirm({
      title: `${meta.label} ${plural(ids.length, "video")}?`,
      text: meta.text,
      confirm: meta.label,
      danger: meta.danger,
    });
    if (!ok) return;
    setBulkBusy(true);
    try {
      const res = await post<{ succeeded: number; failed: number; results: { id: number; ok: boolean; error?: string }[] }>("api/media/bulk", { ids, action });
      invalidateMedia(qc);
      if (res.failed === 0) toast.success(`${plural(res.succeeded, "video")} ${meta.verb}`);
      else if (res.succeeded === 0) toast.error(`None could be ${meta.verb} — ${res.results.find((r) => !r.ok)?.error ?? "not available"}`);
      else toast.show(`${res.succeeded} ${meta.verb}, ${res.failed} skipped (not available for their status)`);
      endSelect();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBulkBusy(false);
    }
  };

  const openFilters = () =>
    nav.openSheet((close) => (
      <FilterSheet
        close={close}
        filter={filterStore.get()}
        platforms={boot.platforms}
        onChange={(f) => filterStore.set((cur) => ({ ...cur, ...f }))}
      />
    ));

  const filtersActive = filter.platform !== "all" || filter.sort !== "new";
  const counts = dash.data ? countsOf(dash.data.counts as unknown as Record<string, number>) : null;

  const toolbar = (
    <>
      {searching ? (
        <div className="toolbar-row">
          <label className="field grow">
            <Search size={18} />
            <input
              autoFocus
              type="search"
              enterKeyHint="search"
              placeholder="Search creator, caption or #id"
              value={search}
              maxLength={100}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Search the library"
            />
            {search && <IconButton icon={X} label="Clear search" size="sm" onClick={() => setSearch("")} style={{ marginRight: -8 }} />}
          </label>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              setSearch("");
              setSearching(false);
            }}
          >
            Cancel
          </Button>
        </div>
      ) : null}
      <div className="chips" role="tablist" aria-label="Status">
        {STATUSES.map((s) => (
          <button
            key={s.value}
            type="button"
            className="chip"
            role="tab"
            aria-selected={filter.status === s.value}
            aria-pressed={filter.status === s.value}
            onClick={() => {
              haptic.select();
              filterStore.set((f) => ({ ...f, status: s.value }));
            }}
          >
            {s.label}
            {counts && s.count && <span className="count num">{counts[s.count]}</span>}
          </button>
        ))}
      </div>
    </>
  );

  const actions = selecting ? (
    <Button variant="ghost" size="sm" onClick={endSelect}>
      Done
    </Button>
  ) : (
    <>
      {!searching && <IconButton icon={Search} label="Search" onClick={() => setSearching(true)} />}
      <IconButton icon={SlidersHorizontal} label="Filter and sort" active={filtersActive} onClick={openFilters} />
      <IconButton
        icon={view === "grid" ? List : LayoutGrid}
        label={view === "grid" ? "Show as list" : "Show as grid"}
        onClick={() => setView.mutate({ library_view: view === "grid" ? "list" : "grid" })}
      />
      <IconButton icon={CheckCheck} label="Select" onClick={() => startSelect()} disabled={!items.length} />
    </>
  );

  const loadMore = () => {
    if (q.hasNextPage && !q.isFetchingNextPage) void q.fetchNextPage();
  };

  return (
    <Screen
      title={selecting ? (selected.size ? `${selected.size} selected` : "Select videos") : "Library"}
      large={!selecting}
      actions={actions}
      toolbar={toolbar}
      enter={enter}
      wide
      noBack
      bottomPad={selecting ? "actionbar" : "tabbar"}
      onScrollEnd={loadMore}
    >
      <div className="section" style={{ paddingTop: 4 }}>
        {filtersActive && (
          <div className="row gap-8 small muted" style={{ margin: "0 2px 12px" }}>
            {filter.platform !== "all" && (
              <span className="pill queued">
                <PlatformGlyph platform={filter.platform} size={12} /> {boot.platforms.find((p) => p.key === filter.platform)?.name}
              </span>
            )}
            {filter.sort === "old" && <span className="pill queued">Oldest first</span>}
            <button className="link-btn" style={{ fontSize: 13 }} onClick={() => filterStore.set((f) => ({ ...f, platform: "all", sort: "new" }))}>
              Reset
            </button>
          </div>
        )}
        {q.isPending ? (
          view === "grid" ? <GridSkeleton /> : <ListSkeleton />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : items.length === 0 ? (
          filter.q ? (
            <EmptyState icon={Search} title="No matches" text={`Nothing matches “${filter.q}”. Try a creator name, words from the caption, or a video number.`} />
          ) : filter.status === "active" && filter.platform === "all" ? (
            <EmptyState
              icon={Film}
              title="Your library is empty"
              text="Paste a link here, or share one to the bot in Telegram. New videos show up here for review."
              action={
                <Button variant="primary" icon={Plus} onClick={() => add()}>
                  Add video
                </Button>
              }
            />
          ) : (
            <EmptyState icon={Film} title="Nothing here" text="No videos match this filter right now." />
          )
        ) : view === "grid" ? (
          <div className="media-grid">
            {items.map((m) => (
              <MediaCard
                key={m.id}
                item={m}
                selecting={selecting}
                selected={selected.has(m.id)}
                onToggle={() => toggle(m.id)}
                onOpen={() => nav.push({ name: "media", id: m.id })}
                onLongPress={selecting ? undefined : () => startSelect(m.id)}
              />
            ))}
          </div>
        ) : (
          <div className="mlist">
            {items.map((m) => (
              <MediaRow
                key={m.id}
                item={m}
                selecting={selecting}
                selected={selected.has(m.id)}
                onToggle={() => toggle(m.id)}
                onOpen={() => nav.push({ name: "media", id: m.id })}
                onLongPress={selecting ? undefined : () => startSelect(m.id)}
              />
            ))}
          </div>
        )}
        {q.hasNextPage && (
          <div className="row" style={{ justifyContent: "center", padding: 20 }}>
            {q.isFetchingNextPage ? <Spinner /> : <Button variant="secondary" size="sm" onClick={loadMore}>Load more</Button>}
          </div>
        )}
        {!q.hasNextPage && items.length > 0 && total !== undefined && (
          <p className="faint tiny" style={{ textAlign: "center", padding: "18px 0 4px" }}>
            {plural(total, "video")}
          </p>
        )}
      </div>

      {selecting && (
        <div className="actionbar" role="toolbar" aria-label="Bulk actions">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setSelected(selected.size === items.length ? new Set() : new Set(items.map((i) => i.id)))}
          >
            {selected.size === items.length ? "None" : "All"}
          </Button>
          <div className="row gap-6 grow" style={{ justifyContent: "flex-end", overflowX: "auto" }}>
            {Object.entries(BULK).map(([key, meta]) => (
              <Button
                key={key}
                size="sm"
                variant={meta.danger ? "danger" : key === "approve" ? "primary" : "secondary"}
                icon={meta.icon}
                disabled={!selected.size || bulkBusy}
                onClick={() => runBulk(key)}
              >
                {meta.label}
              </Button>
            ))}
          </div>
        </div>
      )}
    </Screen>
  );
}

function FilterSheet({
  close,
  filter,
  platforms,
  onChange,
}: {
  close: () => void;
  filter: LibraryFilter;
  platforms: { key: string; name: string }[];
  onChange: (f: Partial<LibraryFilter>) => void;
}) {
  const [platform, setPlatform] = useState(filter.platform);
  const [sort, setSort] = useState(filter.sort);
  return (
    <SheetFrame
      title="Filter & sort"
      onClose={close}
      footer={
        <div className="btn-row">
          <Button
            variant="secondary"
            onClick={() => {
              setPlatform("all");
              setSort("new");
            }}
          >
            Reset
          </Button>
          <Button
            variant="primary"
            onClick={() => {
              onChange({ platform, sort });
              close();
            }}
          >
            Show results
          </Button>
        </div>
      }
    >
      <h3 className="section-label" style={{ marginTop: 6 }}>Platform</h3>
      <div className="chip-wrap" role="radiogroup" aria-label="Platform">
        {[{ key: "all", name: "All" }, ...platforms].map((p) => (
          <button
            key={p.key}
            type="button"
            role="radio"
            className="chip"
            aria-checked={platform === p.key}
            onClick={() => {
              haptic.select();
              setPlatform(p.key);
            }}
          >
            {p.key !== "all" && <PlatformGlyph platform={p.key} size={14} />}
            {p.name.replace(" (Twitter)", "")}
          </button>
        ))}
      </div>
      <h3 className="section-label" style={{ marginTop: 20 }}>Sort</h3>
      <Segmented
        label="Sort"
        value={sort}
        onChange={setSort}
        options={[
          { value: "new", label: "Newest first", icon: ArrowDownWideNarrow },
          { value: "old", label: "Oldest first" },
        ]}
      />
      <div style={{ height: 8 }} />
    </SheetFrame>
  );
}
