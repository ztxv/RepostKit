import {
  Bell,
  Bot,
  Download,
  FileText,
  HardDrive,
  Info,
  MessageSquare,
  Monitor,
  Moon,
  Palette,
  Send,
  Smartphone,
  Sparkles,
  Stethoscope,
  Sun,
  UserRound,
  Zap,
} from "lucide-react";
import { SheetFrame, usePicker } from "../components/sheet";
import { Button, Cell, ErrorState, Group, ListSkeleton, Screen, Segmented, Switch } from "../components/ui";
import { errorMessage } from "../lib/api";
import { bytes } from "../lib/format";
import { useNav } from "../lib/nav";
import { useDashboard, useSettings, useSettingsMutation } from "../lib/queries";
import { useToast } from "../lib/toast";
import type { Bootstrap, SettingsData } from "../lib/types";

/** Shared helpers for settings cells bound to persisted backend settings. */
export function useSettingCells() {
  const s = useSettings();
  const m = useSettingsMutation();
  const toast = useToast();
  const pick = usePicker();
  const set = (changes: Record<string, unknown>, msg?: string) =>
    m.mutate(changes, {
      onSuccess: () => msg && toast.success(msg),
      onError: (e) => toast.error(errorMessage(e)),
    });
  const values = s.data?.values ?? {};
  const label = (key: keyof SettingsData["options"], value: unknown) => {
    const opts = s.data?.options[key] as { value: unknown; label: string }[] | undefined;
    return opts?.find((o) => o.value === value)?.label ?? String(value ?? "");
  };
  const choice = (key: keyof SettingsData["options"], title: string, props: { icon?: React.ComponentType<{ size?: number }>; sub?: string; tone?: "green" | "amber" | "red" | "blue" | "gray" } = {}) => (
    <Cell
      key={key}
      icon={props.icon as never}
      tone={props.tone}
      title={title}
      sub={props.sub}
      value={label(key, values[key])}
      chevron
      onClick={() => {
        const opts = (s.data?.options[key] ?? []) as { value: string | number; label: string }[];
        pick(title, opts, values[key] as string | number, (v) => set({ [key]: v }));
      }}
    />
  );
  const toggle = (key: string, title: string, props: { icon?: React.ComponentType<{ size?: number }>; sub?: string; tone?: "green" | "amber" | "red" | "blue" | "gray" } = {}) => (
    <Cell
      key={key}
      icon={props.icon as never}
      tone={props.tone}
      title={title}
      sub={props.sub}
      right={<Switch checked={!!values[key]} label={title} onChange={(v) => set({ [key]: v })} />}
    />
  );
  return { s, m, set, values, label, choice, toggle };
}

export function SettingsScreen({ boot, enter }: { boot: Bootstrap; enter?: string }) {
  const { s, set, values, label, choice } = useSettingCells();
  const nav = useNav();
  const dash = useDashboard();
  const openInterface = () => nav.openSheet((close) => <InterfaceSheet close={close} current={(values.interface_mode as string) ?? boot.settings.interface_mode} onPick={(v) => set({ interface_mode: v })} />);
  const theme = (values.theme as string) ?? boot.settings.theme;
  return (
    <Screen title="Settings" large enter={enter} noBack>
      {s.isError && !s.data ? (
        <ErrorState error={s.error} onRetry={() => s.refetch()} />
      ) : !s.data ? (
        <div className="section">
          <ListSkeleton thumb={false} count={6} />
        </div>
      ) : (
        <>
          <div className="section">
            <h2 className="section-label">Appearance</h2>
            <div className="group">
              <div className="cell stacked">
                <div className="row gap-12">
                  <span className="cell-icon">
                    <Palette size={17} />
                  </span>
                  <span className="cell-title grow">Theme</span>
                </div>
                <Segmented
                  label="Theme"
                  value={theme}
                  onChange={(v) => set({ theme: v })}
                  options={[
                    { value: "system", label: "Auto", icon: Monitor, aria: "Follow Telegram" },
                    { value: "light", label: "Light", icon: Sun },
                    { value: "dark", label: "Dark", icon: Moon },
                  ]}
                />
              </div>
              <Cell
                icon={Zap}
                title="Reduce motion"
                sub="Minimise animations in the app"
                right={<Switch checked={!!values.reduced_motion} label="Reduce motion" onChange={(v) => set({ reduced_motion: v })} />}
              />
              <Cell icon={Smartphone} title="Interface" sub="How RepostKit opens in Telegram" value={label("interface_mode", values.interface_mode)} chevron onClick={openInterface} />
            </div>
          </div>

          <Group label="Collecting">
            <Cell icon={Download} title="Downloads" sub="Quality, previews, duplicates" value={label("download_quality", values.download_quality)} chevron onClick={() => nav.push({ name: "downloads" })} />
            <Cell icon={Sparkles} title="Captions & hashtags" sub="Presets, hashtag groups, defaults" chevron onClick={() => nav.push({ name: "captions" })} />
            <Cell icon={FileText} title="Content & schedule" sub="Caption mode, timezone, reminders" value={String(values.timezone ?? "").replace(/_/g, " ")} chevron onClick={() => nav.push({ name: "content" })} />
          </Group>

          <Group label="Publishing">
            <Cell icon={Bot} tone="blue" title="Publishing automation" sub="Manual review, auto-publish, pause" value={dash.data?.automation ? (dash.data.automation.paused ? "Paused" : dash.data.automation.mode_label) : undefined} chevron onClick={() => nav.push({ name: "automation" })} />
          </Group>

          <Group label="Telegram">
            {boot.features.telegram_delivery && choice("video_save_method", "Save Video button", { icon: Send, tone: "amber", sub: "Telegram chat avoids the iPhone Files app" })}
            <Cell icon={Bell} tone="amber" title="Notifications" sub="What the bot tells you, and how" chevron onClick={() => nav.push({ name: "notifications" })} />
            <Cell icon={MessageSquare} tone="amber" title="Chat tidiness" sub="Auto-delete bot messages" chevron onClick={() => nav.push({ name: "chat" })} />
          </Group>

          <Group label="System">
            <Cell icon={HardDrive} tone="green" title="Storage" sub="Usage, retention, cleanup" value={dash.data ? bytes(dash.data.storage.media_bytes) : undefined} chevron onClick={() => nav.push({ name: "storage" })} />
            <Cell icon={UserRound} tone="blue" title="Accounts" sub="Telegram bot, Instagram" chevron onClick={() => nav.push({ name: "accounts" })} />
            <Cell icon={Stethoscope} tone="blue" title="Diagnostics" sub="Health checks and versions" chevron onClick={() => nav.push({ name: "diagnostics" })} />
          </Group>

          <Group label="About" foot="Self-hosted. Your videos and data stay on your machine.">
            <Cell icon={Info} tone="gray" title={boot.app.name} sub={boot.app.tagline} value={`v${boot.app.version}`} />
          </Group>
        </>
      )}
    </Screen>
  );
}

function InterfaceSheet({ close, current, onPick }: { close: () => void; current: string; onPick: (v: string) => void }) {
  const opts = [
    {
      value: "miniapp",
      title: "Mini App",
      text: "The chat menu button opens this app. The bot keeps the chat quiet and sends notifications with an “Open in App” button.",
    },
    {
      value: "classic",
      title: "Classic Telegram",
      text: "The bot's in-chat dashboard is your main interface, exactly as before. This app stays available from the dashboard.",
    },
  ];
  return (
    <SheetFrame title="Interface" onClose={close}>
      <div className="stack gap-8">
        {opts.map((o) => (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={current === o.value}
            className="card card-pad"
            style={{ textAlign: "left", borderColor: current === o.value ? "var(--accent-2)" : undefined, boxShadow: current === o.value ? "0 0 0 1px var(--accent-2)" : undefined }}
            onClick={() => {
              close();
              if (o.value !== current) onPick(o.value);
            }}
          >
            <div className="row gap-8">
              <span className="strong grow">{o.title}</span>
              {current === o.value && <span className="pill queued">Current</span>}
            </div>
            <p className="small muted" style={{ marginTop: 6 }}>
              {o.text}
            </p>
          </button>
        ))}
      </div>
      <p className="faint tiny" style={{ margin: "14px 4px 4px" }}>
        Switching never deletes, resets or interrupts anything. Both interfaces share the same library, queue and settings. Send <b>/dashboard</b> to the bot any time for the classic dashboard.
      </p>
      <div style={{ height: 4 }} />
      <Button variant="secondary" block onClick={close}>
        Close
      </Button>
    </SheetFrame>
  );
}
