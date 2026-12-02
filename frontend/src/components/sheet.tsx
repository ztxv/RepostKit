import { Check, X } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { useNav, type SheetSpec } from "../lib/nav";
import { haptic } from "../lib/telegram";
import { IconButton } from "./ui";

/** Renders the open bottom sheets (dialogs on wide screens). */
export function SheetHost() {
  const nav = useNav();
  return (
    <>
      {nav.sheets.map((s) => (
        <SheetLayer key={s.id} spec={s} />
      ))}
    </>
  );
}

function SheetLayer({ spec }: { spec: SheetSpec }) {
  const nav = useNav();
  const ref = useRef<HTMLDivElement>(null);
  const close = () => nav.closeSheet(spec.id);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    const el = ref.current;
    // Focus the first field if there is one, else the sheet itself.
    const field = el?.querySelector<HTMLElement>("[data-autofocus]");
    (field ?? el)?.focus({ preventScroll: true });
    return () => prev?.focus?.({ preventScroll: true });
  }, []);
  return (
    <div className={`sheet-root${spec.closing ? " closing" : ""}`}>
      <div className="scrim" onClick={close} aria-hidden />
      <div className="sheet" role="dialog" aria-modal="true" ref={ref} tabIndex={-1}>
        {spec.render(close)}
      </div>
    </div>
  );
}

export function SheetFrame({
  title,
  children,
  footer,
  onClose,
  bodyClass = "",
}: {
  title?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  onClose: () => void;
  bodyClass?: string;
}) {
  return (
    <>
      <div className="sheet-handle" aria-hidden />
      {title && (
        <div className="sheet-head">
          <h2 className="sheet-title">{title}</h2>
          <IconButton icon={X} label="Close" onClick={onClose} size="sm" />
        </div>
      )}
      <div className={`sheet-body ${bodyClass}`}>{children}</div>
      {footer && <div className="sheet-foot">{footer}</div>}
    </>
  );
}

export interface MenuItemSpec {
  label: string;
  sub?: string;
  icon?: React.ComponentType<{ size?: number }>;
  danger?: boolean;
  onSelect: () => void;
  hidden?: boolean;
}

/** An action menu sheet. */
export function useMenu() {
  const nav = useNav();
  return (title: string | undefined, items: MenuItemSpec[]) =>
    nav.openSheet((close) => (
      <SheetFrame title={title} onClose={close}>
        <div className="menu" role="menu">
          {items
            .filter((i) => !i.hidden)
            .map((i) => (
              <button
                key={i.label}
                type="button"
                role="menuitem"
                className={`menu-item${i.danger ? " danger" : ""}`}
                onClick={() => {
                  haptic.tap("light");
                  close();
                  window.setTimeout(i.onSelect, 60);
                }}
              >
                {i.icon && <i.icon size={20} />}
                <span className="grow">
                  {i.label}
                  {i.sub && <span className="sub">{i.sub}</span>}
                </span>
              </button>
            ))}
        </div>
      </SheetFrame>
    ));
}

/** Single-choice picker sheet. */
export function usePicker() {
  const nav = useNav();
  return <T extends string | number>(title: string, options: { value: T; label: string; sub?: string }[], current: T, onPick: (v: T) => void) =>
    nav.openSheet((close) => (
      <SheetFrame title={title} onClose={close}>
        <div className="menu" role="radiogroup" aria-label={title}>
          {options.map((o) => (
            <button
              key={String(o.value)}
              type="button"
              role="radio"
              aria-checked={o.value === current}
              className="menu-item radio-item"
              onClick={() => {
                haptic.select();
                close();
                if (o.value !== current) onPick(o.value);
              }}
            >
              <span className="grow">
                {o.label}
                {o.sub && <span className="sub">{o.sub}</span>}
              </span>
              {o.value === current && <Check size={20} className="check" />}
            </button>
          ))}
        </div>
      </SheetFrame>
    ));
}

/** Confirmation sheet; resolves true when confirmed. */
export function useConfirm() {
  const nav = useNav();
  return (opts: { title: string; text?: ReactNode; confirm: string; danger?: boolean }) =>
    new Promise<boolean>((resolve) => {
      let answered = false;
      nav.openSheet(
        (close) => (
          <SheetFrame title={opts.title} onClose={close}>
            {opts.text && (
              <p className="muted" style={{ fontSize: 14.5, margin: "0 4px 16px" }}>
                {opts.text}
              </p>
            )}
            <div className="stack gap-8">
              <button
                type="button"
                className={`btn block ${opts.danger ? "btn-danger-solid" : "btn-primary"}`}
                onClick={() => {
                  haptic.tap("medium");
                  answered = true;
                  resolve(true);
                  close();
                }}
              >
                {opts.confirm}
              </button>
              <button type="button" className="btn block btn-secondary" onClick={close}>
                Cancel
              </button>
            </div>
          </SheetFrame>
        ),
        () => {
          if (!answered) resolve(false);
        },
      );
    });
}
