import { CircleAlert, CircleCheck, Info } from "lucide-react";
import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { haptic } from "./telegram";

type Kind = "success" | "error" | "info";
interface ToastItem {
  id: number;
  kind: Kind;
  message: string;
  action?: { label: string; run: () => void };
  out?: boolean;
}
interface ToastApi {
  show(message: string, kind?: Kind, action?: ToastItem["action"]): void;
  success(message: string, action?: ToastItem["action"]): void;
  error(message: string, action?: ToastItem["action"]): void;
}

const Ctx = createContext<ToastApi | null>(null);
let seq = 0;

export function ToastProvider({ children, raised }: { children: ReactNode; raised?: boolean }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const timers = useRef(new Map<number, number>());

  const dismiss = useCallback((id: number) => {
    setItems((cur) => cur.map((t) => (t.id === id ? { ...t, out: true } : t)));
    window.setTimeout(() => setItems((cur) => cur.filter((t) => t.id !== id)), 200);
    const timer = timers.current.get(id);
    if (timer) window.clearTimeout(timer);
    timers.current.delete(id);
  }, []);

  const show = useCallback(
    (message: string, kind: Kind = "info", action?: ToastItem["action"]) => {
      const id = ++seq;
      if (kind === "success") haptic.notify("success");
      if (kind === "error") haptic.notify("error");
      setItems((cur) => [...cur.slice(-2), { id, kind, message, action }]);
      timers.current.set(id, window.setTimeout(() => dismiss(id), action ? 5000 : kind === "error" ? 4500 : 2600));
    },
    [dismiss],
  );

  const api = useMemo<ToastApi>(
    () => ({
      show,
      success: (m, a) => show(m, "success", a),
      error: (m, a) => show(m, "error", a),
    }),
    [show],
  );

  return (
    <Ctx.Provider value={api}>
      {children}
      <div className={`toasts${raised ? " raised" : ""}`} role="status" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`toast ${t.kind}${t.out ? " out" : ""}`}>
            <span className="t-ico">
              {t.kind === "success" ? <CircleCheck size={18} /> : t.kind === "error" ? <CircleAlert size={18} /> : <Info size={18} />}
            </span>
            <span>{t.message}</span>
            {t.action && (
              <button
                className="toast-action"
                onClick={() => {
                  t.action!.run();
                  dismiss(t.id);
                }}
              >
                {t.action.label}
              </button>
            )}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useToast outside ToastProvider");
  return ctx;
}
