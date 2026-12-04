import {
  Ban,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CircleHelp,
  Clock3,
  ListOrdered,
  Send,
  Trash2,
  TriangleAlert,
  WifiOff,
  type LucideIcon,
} from "lucide-react";
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";
import { ApiError, errorMessage } from "../lib/api";
import { showInlineBack, useNav } from "../lib/nav";
import { haptic } from "../lib/telegram";
import type { Category, Status } from "../lib/types";

// ---- buttons --------------------------------------------------------------------------

type Variant = "primary" | "secondary" | "tonal" | "ghost" | "danger" | "danger-solid";

export function Button({
  variant = "secondary",
  size,
  block,
  loading,
  icon: Icon,
  children,
  className = "",
  onClick,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: "sm";
  block?: boolean;
  loading?: boolean;
  icon?: LucideIcon;
}) {
  const cls = ["btn", `btn-${variant}`, size, block && "block", loading && "loading", className].filter(Boolean).join(" ");
  return (
    <button
      type="button"
      className={cls}
      disabled={rest.disabled || loading}
      aria-busy={loading || undefined}
      onClick={(e) => {
        haptic.tap(variant === "primary" ? "medium" : "light");
        onClick?.(e);
      }}
      {...rest}
    >
      {loading && <span className="spin" aria-hidden />}
      {Icon && <Icon size={size === "sm" ? 16 : 18} aria-hidden />}
      {children && <span>{children}</span>}
    </button>
  );
}

export function IconButton({
  icon: Icon,
  label,
  active,
  size,
  className = "",
  onClick,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { icon: LucideIcon; label: string; active?: boolean; size?: "sm" }) {
  return (
    <button
      type="button"
      className={`icon-btn${active ? " active" : ""}${size ? ` ${size}` : ""} ${className}`}
      aria-label={label}
      title={label}
      onClick={(e) => {
        haptic.tap("light");
        onClick?.(e);
      }}
      {...rest}
    >
      <Icon size={size === "sm" ? 18 : 21} aria-hidden />
    </button>
  );
}

export function Spinner({ large }: { large?: boolean }) {
  return <span className={`spin${large ? " lg" : ""}`} role="progressbar" aria-label="Loading" />;
}

// ---- segmented & switch --------------------------------------------------------------

export function Segmented<T extends string | number>({
  value,
  options,
  onChange,
  label,
  small,
}: {
  value: T;
  options: { value: T; label: ReactNode; icon?: LucideIcon; aria?: string }[];
  onChange: (v: T) => void;
  label: string;
  small?: boolean;
}) {
  const idx = Math.max(0, options.findIndex((o) => o.value === value));
  return (
    <div className={`segmented${small ? " sm" : ""}`} role="radiogroup" aria-label={label}>
      <span
        className="seg-thumb"
        aria-hidden
        style={{ left: 3, width: `calc((100% - 6px) / ${options.length})`, transform: `translateX(${idx * 100}%)` }}
      />
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          aria-label={o.aria}
          onClick={() => {
            if (o.value !== value) {
              haptic.select();
              onChange(o.value);
            }
          }}
        >
          {o.icon && <o.icon size={16} aria-hidden />}
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Switch({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      className="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        haptic.select();
        onChange(!checked);
      }}
    />
  );
}

// ---- list cells ------------------------------------------------------------------------

export function Cell({
  icon: Icon,
  tone,
  title,
  sub,
  value,
  chevron,
  onClick,
  right,
  danger,
  disabled,
}: {
  icon?: LucideIcon;
  tone?: "green" | "amber" | "red" | "blue" | "gray" | "accent";
  title: ReactNode;
  sub?: ReactNode;
  value?: ReactNode;
  chevron?: boolean;
  onClick?: () => void;
  right?: ReactNode;
  danger?: boolean;
  disabled?: boolean;
}) {
  const body = (
    <>
      {Icon && (
        <span className={`cell-icon${tone ? ` ${tone}` : ""}`}>
          <Icon size={17} aria-hidden />
        </span>
      )}
      <span className="cell-body">
        <span className="cell-title" style={{ display: "block" }}>
          {title}
        </span>
        {sub && (
          <span className="cell-sub" style={{ display: "block" }}>
            {sub}
          </span>
        )}
      </span>
      {value !== undefined && <span className="cell-value">{value}</span>}
      {right}
      {chevron && <ChevronRight size={18} className="cell-chevron" aria-hidden />}
    </>
  );
  const cls = `cell${danger ? " danger" : ""}`;
  if (onClick)
    return (
      <button
        type="button"
        className={cls}
        disabled={disabled}
        onClick={() => {
          haptic.tap("light");
          onClick();
        }}
      >
        {body}
      </button>
    );
  return <div className={cls}>{body}</div>;
}

export function Group({ label, foot, children }: { label?: ReactNode; foot?: ReactNode; children: ReactNode }) {
  return (
    <div className="section">
      {label && <h2 className="section-label">{label}</h2>}
      <div className="group">{children}</div>
      {foot && <p className="section-foot">{foot}</p>}
    </div>
  );
}

// ---- status ---------------------------------------------------------------------------

const STATUS_META: Record<Status, { cls: string; icon: LucideIcon; label: string }> = {
  PENDING_REVIEW: { cls: "pending", icon: Clock3, label: "Pending" },
  APPROVED: { cls: "approved", icon: Check, label: "Approved" },
  QUEUED: { cls: "queued", icon: ListOrdered, label: "Queued" },
  MARKED_PUBLISHED: { cls: "published", icon: Send, label: "Published" },
  REJECTED: { cls: "rejected", icon: Ban, label: "Rejected" },
  DISCARDED: { cls: "discarded", icon: Trash2, label: "Discarded" },
};

export function StatusPill({ status, onMedia, full }: { status: Status; onMedia?: boolean; full?: string }) {
  const m = STATUS_META[status] ?? STATUS_META.PENDING_REVIEW;
  return (
    <span className={`pill ${onMedia ? "on-media" : m.cls}`}>
      <m.icon size={13} strokeWidth={2.4} aria-hidden />
      {full ?? m.label}
    </span>
  );
}

const CATEGORY_META: Record<Category, { icon: LucideIcon; label: string }> = {
  operational: { icon: CircleCheck, label: "Operational" },
  degraded: { icon: TriangleAlert, label: "Degraded" },
  failed: { icon: CircleAlert, label: "Failed" },
  not_configured: { icon: CircleDashed, label: "Not configured" },
  not_verified: { icon: CircleHelp, label: "Not yet verified" },
  info: { icon: CircleDashed, label: "Info" },
};

export function CategoryPill({ category }: { category: Category }) {
  const m = CATEGORY_META[category] ?? CATEGORY_META.info;
  return (
    <span className={`pill ${category}`}>
      <m.icon size={13} strokeWidth={2.4} aria-hidden />
      {m.label}
    </span>
  );
}

// ---- platform glyphs (simple, generic marks — not the platforms' logos) ---------------

export function PlatformGlyph({ platform, size = 15 }: { platform: string; size?: number }) {
  const common = { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2.2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true };
  if (platform === "tiktok")
    return (
      <svg {...common}>
        <path d="M14 3v11.5a3.5 3.5 0 1 1-3.5-3.5" />
        <path d="M14 3c.4 2.6 2.2 4.4 5 4.6" />
      </svg>
    );
  if (platform === "instagram")
    return (
      <svg {...common}>
        <rect x="3.5" y="3.5" width="17" height="17" rx="5" />
        <circle cx="12" cy="12" r="3.8" />
        <circle cx="17.2" cy="6.8" r="0.6" fill="currentColor" />
      </svg>
    );
  if (platform === "x")
    return (
      <svg {...common}>
        <path d="M5 4.5l14 15M19 4.5l-14 15" />
      </svg>
    );
  if (platform === "reddit")
    return (
      <svg {...common}>
        <ellipse cx="12" cy="14.5" rx="7.5" ry="5" />
        <path d="M12 9.5l1.4-5 4 1" />
        <circle cx="18.6" cy="5.6" r="1.2" />
        <circle cx="9.3" cy="14" r="0.4" fill="currentColor" />
        <circle cx="14.7" cy="14" r="0.4" fill="currentColor" />
      </svg>
    );
  if (platform === "threads")
    return (
      <svg {...common}>
        <path d="M16.4 10.6C15.8 7.8 14 6.4 11.8 6.4 8.9 6.4 7 8.9 7 12.2s1.9 5.6 5 5.6c2.6 0 4.6-1.5 4.6-3.7 0-2-1.7-3.1-4.1-3.1-1.6 0-2.9.8-2.9 2 0 1.1 1 1.8 2.2 1.8 2.2 0 3.3-1.8 3.3-4.6" />
      </svg>
    );
  return (
    <svg {...common}>
      <circle cx="12" cy="12" r="8" />
    </svg>
  );
}

// ---- images ---------------------------------------------------------------------------

export function LazyImg({ src, alt = "", className = "" }: { src: string | null; alt?: string; className?: string }) {
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setLoaded(false);
    setFailed(false);
  }, [src]);
  if (!src || failed) return null;
  return (
    <img
      src={src}
      alt={alt}
      loading="lazy"
      decoding="async"
      draggable={false}
      className={`${className}${loaded ? " loaded" : ""}`}
      onLoad={() => setLoaded(true)}
      onError={() => setFailed(true)}
    />
  );
}

// ---- progress -------------------------------------------------------------------------

export function Progress({ value, label }: { value: number | null; label: string }) {
  if (value == null)
    return (
      <div className="progress indeterminate" role="progressbar" aria-label={label}>
        <i />
      </div>
    );
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
  return (
    <div className="progress" role="progressbar" aria-label={label} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
      <i style={{ width: `${pct}%` }} />
    </div>
  );
}

// ---- states ---------------------------------------------------------------------------

export function EmptyState({ icon: Icon, title, text, action }: { icon: LucideIcon; title: string; text?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-ico">
        <Icon size={28} aria-hidden />
      </div>
      <h3>{title}</h3>
      {text && <p>{text}</p>}
      {action}
    </div>
  );
}

export function ErrorState({ error, onRetry, compact }: { error: unknown; onRetry?: () => void; compact?: boolean }) {
  const offline = error instanceof ApiError && error.offline;
  const gone = error instanceof ApiError && error.status === 404;
  if (compact)
    return (
      <div className="banner error" role="alert">
        {offline ? <WifiOff size={18} /> : <CircleAlert size={18} />}
        <span className="grow">{errorMessage(error)}</span>
        {onRetry && (
          <Button size="sm" variant="secondary" onClick={onRetry}>
            Retry
          </Button>
        )}
      </div>
    );
  return (
    <EmptyState
      icon={offline ? WifiOff : CircleAlert}
      title={offline ? "You're offline" : gone ? "Not found" : "Couldn't load this"}
      text={errorMessage(error)}
      action={
        onRetry && !gone ? (
          <Button variant="secondary" onClick={onRetry}>
            Try again
          </Button>
        ) : undefined
      }
    />
  );
}

export function Sk({ w, h, r, style }: { w?: number | string; h?: number | string; r?: number; style?: React.CSSProperties }) {
  return <div className="sk" style={{ width: w ?? "100%", height: h ?? 12, borderRadius: r, ...style }} aria-hidden />;
}

export function GridSkeleton({ count = 6 }: { count?: number }) {
  return (
    <div className="media-grid" aria-busy="true" aria-label="Loading">
      {Array.from({ length: count }, (_, i) => (
        <div key={i}>
          <Sk h="auto" r={14} style={{ aspectRatio: "9 / 14" }} />
          <Sk w="60%" style={{ marginTop: 10 }} />
          <Sk w="85%" h={10} style={{ marginTop: 6 }} />
        </div>
      ))}
    </div>
  );
}

export function ListSkeleton({ count = 5, thumb = true }: { count?: number; thumb?: boolean }) {
  return (
    <div aria-busy="true" aria-label="Loading">
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="row gap-12" style={{ padding: "10px 0" }}>
          {thumb && <Sk w={56} h={78} r={10} />}
          <div className="grow">
            <Sk w="45%" />
            <Sk w="80%" h={10} style={{ marginTop: 8 }} />
            <Sk w="30%" h={10} style={{ marginTop: 8 }} />
          </div>
        </div>
      ))}
    </div>
  );
}

// ---- screen chrome -------------------------------------------------------------------

export function Screen({
  title,
  large,
  actions,
  leading,
  children,
  toolbar,
  className = "",
  wide,
  enter,
  noBack,
  bottomPad = "tabbar",
  onScrollEnd,
  scrollRef,
}: {
  title?: ReactNode;
  large?: boolean;
  actions?: ReactNode;
  leading?: ReactNode;
  children: ReactNode;
  toolbar?: ReactNode;
  className?: string;
  wide?: boolean;
  enter?: string;
  noBack?: boolean;
  bottomPad?: "tabbar" | "actionbar";
  onScrollEnd?: () => void;
  scrollRef?: React.RefObject<HTMLDivElement | null>;
}) {
  const nav = useNav();
  const own = useRef<HTMLDivElement>(null);
  const ref = scrollRef ?? own;
  const [scrolled, setScrolled] = useState(false);
  const endRef = useRef(onScrollEnd);
  endRef.current = onScrollEnd;
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const on = () => {
      setScrolled(el.scrollTop > 4);
      if (endRef.current && el.scrollHeight - el.scrollTop - el.clientHeight < 600) endRef.current();
    };
    el.addEventListener("scroll", on, { passive: true });
    return () => el.removeEventListener("scroll", on);
  }, [ref]);
  const showBack = !noBack && nav.stacks[nav.tab].length > 1 && showInlineBack();
  return (
    <div ref={ref} className={`screen${bottomPad === "actionbar" ? " with-actionbar" : ""} ${enter ? `enter-${enter}` : ""} ${className}`}>
      <div className={`screen-inner${wide ? " wide" : ""}`}>
        {(title || actions || leading) && (
          <header className={`appbar${scrolled && !toolbar ? " scrolled" : ""}`}>
            {showBack && <IconButton icon={ChevronLeft} label="Back" className="back" onClick={() => nav.back()} />}
            {leading}
            {title && <h1 className={`appbar-title${large ? " large" : ""}`}>{title}</h1>}
            {actions && <div className="appbar-actions">{actions}</div>}
          </header>
        )}
        {toolbar && <div className={`toolbar${scrolled ? " scrolled" : ""}`}>{toolbar}</div>}
        {children}
      </div>
    </div>
  );
}

export function Section({ title, action, children, className = "" }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`section ${className}`}>
      {(title || action) && (
        <div className="section-head">
          {title && <h2 className="section-title">{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

// ---- metrics ----------------------------------------------------------------------------

/** One metric of the Home strip (also used by the Appearance preview). */
export function Stat({ label, value, icon: Icon, onClick }: { label: string; value: number | undefined; icon: LucideIcon; onClick?: () => void }) {
  return (
    <button type="button" className="stat" onClick={onClick} aria-label={`${label}: ${value ?? "loading"}`}>
      <span className="stat-top">
        <Icon size={15} aria-hidden />
        {label}
      </span>
      {value === undefined ? <Sk w={44} h={26} /> : <span className="stat-value">{value}</span>}
    </button>
  );
}
