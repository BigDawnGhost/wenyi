import { useEffect, useState } from "react";
import { UiIcon, type IconName } from "../UiIcon/UiIcon";
import "./Toast.css";

/** Tiny module-level toast bus: any module can call toast.success/error/info/warning; <ToastHost/> renders them. */
export type ToastKind = "success" | "error" | "info" | "warning";
type ToastItem = { id: number; kind: ToastKind; message: string };
type Listener = (items: ToastItem[]) => void;

let items: ToastItem[] = [];
let nextId = 1;
const listeners = new Set<Listener>();
const emit = () => listeners.forEach((l) => l(items));

function push(kind: ToastKind, message: string, durationMs: number) {
  const id = nextId++;
  items = [...items, { id, kind, message }];
  emit();
  setTimeout(() => {
    items = items.filter((t) => t.id !== id);
    emit();
  }, durationMs);
}

export const toast = {
  success: (message: string) => push("success", message, 1000),
  error: (message: string) => push("error", message, 10000),
  info: (message: string) => push("info", message, 5000),
  warning: (message: string) => push("warning", message, 10000),
};

const ICONS: Record<ToastKind, IconName> = { success: "check", error: "alert", info: "info", warning: "alert" };

/** Mounted once at the app root; renders the bottom-centred toast stack. */
export function ToastHost() {
  const [current, setCurrent] = useState<ToastItem[]>(items);
  useEffect(() => {
    listeners.add(setCurrent);
    return () => {
      listeners.delete(setCurrent);
    };
  }, []);
  return (
    <div className="toast-stack" aria-live="polite">
      {current.map((t) => (
        <div key={t.id} className={`toast toast--${t.kind}`} role={t.kind === "error" || t.kind === "warning" ? "alert" : "status"}>
          <UiIcon name={ICONS[t.kind]} className="icon--sm" />
          <span>{t.message}</span>
        </div>
      ))}
    </div>
  );
}
