import { Bell, Bot, Check, Clock3, ListOrdered, Monitor, Moon, Send, Sun, ThumbsUp, Zap } from "lucide-react";
import { AutoPill } from "../components/autopublish";
import { Thumb } from "../components/media";
import { Button, Cell, Group, Screen, Segmented, Stat, StatusPill, Switch } from "../components/ui";
import { useNow } from "../lib/hooks";
import { haptic, telegramScheme } from "../lib/telegram";
import { FAMILIES, FAMILY_META, isFamily, isMode, resolveScheme, type Family, type Mode, type Scheme } from "../lib/theme";
import type { Bootstrap, MediaSummary } from "../lib/types";
import { useSettingCells } from "./Settings";

/**
 * Settings → Appearance (V2.5). Choosing a collection or colour mode only changes two
 * presentational preferences; it never touches the queue, schedules or publishing.
 */
export function AppearanceSettings({ boot, enter }: { boot: Bootstrap; enter?: string }) {
  const { values, set } = useSettingCells();
  useNow(60_000); // keep "System is currently …" fresh
  const family: Family = isFamily(values.theme_family) ? values.theme_family : boot.settings.theme_family;
  const mode: Mode = isMode(values.theme) ? values.theme : boot.settings.theme;
  const device: Scheme = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  const tg = telegramScheme();
  const scheme = resolveScheme(mode, tg, device);
  const systemNow = resolveScheme("system", tg, device);
  return (
    <Screen title="Appearance" enter={enter}>
      <div className="section">
        <h2 className="section-label">Collection</h2>
        <div className="theme-picker" role="radiogroup" aria-label="Theme collection">
          {FAMILIES.map((f) => (
            <button
              key={f}
              type="button"
              role="radio"
              aria-checked={family === f}
              className="theme-option"
              onClick={() => {
                if (f === family) return;
                haptic.select();
                set({ theme_family: f });
              }}
            >
              <span className="theme-swatch theme-scope" data-family={f} data-theme={scheme} aria-hidden>
                <span className="sw-nav">
                  <i className="sw-logo" />
                  <i className="sw-item on" />
                  <i className="sw-item" />
                  <i className="sw-item" />
                </span>
                <span className="sw-main">
                  <span className="sw-title">Aa</span>
                  <span className="sw-metrics">
                    <i />
                    <i />
                    <i />
                  </span>
                  <span className="sw-row">
                    <i className="sw-thumb" />
                    <span className="sw-lines">
                      <i />
                      <i className="short" />
                    </span>
                    <i className="sw-btn" />
                  </span>
                </span>
              </span>
              <span className="theme-meta">
                <span className="theme-name">
                  {FAMILY_META[f].name}
                  {family === f && <Check size={16} aria-hidden className="theme-check" />}
                </span>
                <span className="theme-tagline">{FAMILY_META[f].tagline}</span>
                <span className="theme-text">{FAMILY_META[f].text}</span>
              </span>
            </button>
          ))}
        </div>
      </div>

      <div className="section">
        <h2 className="section-label">Colour mode</h2>
        <Segmented
          label="Colour mode"
          value={mode}
          onChange={(v) => set({ theme: v })}
          options={[
            { value: "light", label: "Light", icon: Sun },
            { value: "dark", label: "Dark", icon: Moon },
            { value: "system", label: "System", icon: Monitor, aria: "System (follow Telegram)" },
          ]}
        />
        <p className="section-foot">
          System follows {tg ? "Telegram's" : "this device's"} appearance — {systemNow} right now. Light and Dark always override it. Your choice is saved and
          used on all your devices.
        </p>
      </div>

      <Group label="Motion">
        <Cell
          icon={Zap}
          title="Reduce motion"
          sub="Minimise animations and transitions"
          right={<Switch checked={!!values.reduced_motion} label="Reduce motion" onChange={(v) => set({ reduced_motion: v })} />}
        />
      </Group>

      <div className="section">
        <h2 className="section-label">Preview · sample data</h2>
        <Preview />
        <p className="section-foot">Appearance only changes how RepostKit looks. It never changes your queue, schedules or publishing.</p>
      </div>
    </Screen>
  );
}

const SAMPLE: MediaSummary = {
  id: 0,
  platform: "tiktok",
  platform_name: "TikTok",
  creator: "Sample creator",
  creator_handle: "@sample.creator",
  community: null,
  caption: "Sample caption — golden hour over the harbour 🌅 夕焼けの港",
  status: "QUEUED",
  status_label: "Queued",
  saved: false,
  duration: 27,
  width: 1080,
  height: 1920,
  file_size: null,
  created_at: new Date(0).toISOString(),
  queue_position: 1,
  scheduled_at: null,
  published_at: null,
  files_available: true,
  thumb_url: null,
  poster_url: null,
};

/** Real application components rendered with sample values (no data is read or written). */
function Preview() {
  return (
    <div className="appearance-preview" inert>
      <div className="metrics stats">
        <Stat label="To review" value={4} icon={Clock3} />
        <Stat label="Approved" value={2} icon={ThumbsUp} />
        <Stat label="In queue" value={3} icon={ListOrdered} />
        <Stat label="Published" value={12} icon={Send} />
      </div>
      <div className="card preview-row">
        <Thumb item={SAMPLE} />
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="strong ellipsis">{SAMPLE.creator_handle}</div>
          <div className="muted small clamp-2">{SAMPLE.caption}</div>
          <div className="row gap-6" style={{ marginTop: 8, flexWrap: "wrap" }}>
            <AutoPill display="scheduled" label="Scheduled" />
            <span className="pill approved">
              <Bell size={12} aria-hidden /> Reminder
            </span>
            <StatusPill status="QUEUED" />
          </div>
        </div>
      </div>
      <div className="btn-row">
        <Button variant="primary" icon={Bot}>
          Publish
        </Button>
        <Button variant="secondary">Edit caption</Button>
      </div>
    </div>
  );
}
