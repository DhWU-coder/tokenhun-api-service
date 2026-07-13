import { useEffect, useId, type ReactNode } from "react";
import { X } from "lucide-react";


interface DialogProps {
  title: string;
  eyebrow?: string;
  children: ReactNode;
  actions: ReactNode;
  busy?: boolean;
  onClose: () => void;
}


export function Dialog({ title, eyebrow, children, actions, busy = false, onClose }: DialogProps) {
  const titleId = useId();

  useEffect(() => {
    // 弹窗打开期间锁定页面滚动，避免背景内容误滚动。
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previousOverflow;
    };
  }, []);

  useEffect(() => {
    // 即使焦点暂时停留在背景按钮，Escape 也应当关闭当前弹窗。
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) {
        event.preventDefault();
        onClose();
      }
    };
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [busy, onClose]);

  return (
    <div
      className="app-dialog-backdrop"
      onMouseDown={(event) => {
        if (!busy && event.target === event.currentTarget) onClose();
      }}
    >
      <section
        className="app-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={(event) => {
          if (event.key === "Escape" && !busy) {
            event.preventDefault();
            onClose();
          }
        }}
      >
        <header className="app-dialog-head">
          <div>
            {eyebrow ? <p className="app-dialog-eyebrow">{eyebrow}</p> : null}
            <h2 id={titleId}>{title}</h2>
          </div>
          <button className="icon-button" aria-label="关闭弹窗" disabled={busy} onClick={onClose}>
            <X size={18} />
          </button>
        </header>
        <div className="app-dialog-body">{children}</div>
        <footer className="app-dialog-actions">{actions}</footer>
      </section>
    </div>
  );
}


interface ConfirmDialogProps {
  title: string;
  message: string;
  confirmLabel: string;
  busy?: boolean;
  danger?: boolean;
  error?: string;
  onConfirm: () => void;
  onClose: () => void;
}


export function ConfirmDialog({
  title,
  message,
  confirmLabel,
  busy = false,
  danger = false,
  error = "",
  onConfirm,
  onClose
}: ConfirmDialogProps) {
  return (
    <Dialog
      title={title}
      eyebrow="请确认此操作"
      busy={busy}
      onClose={onClose}
      actions={(
        <>
          <button className="secondary-button" disabled={busy} onClick={onClose}>取消</button>
          <button className={danger ? "danger-button" : "primary-button"} disabled={busy} onClick={onConfirm}>
            {busy ? "处理中…" : confirmLabel}
          </button>
        </>
      )}
    >
      <p className="app-dialog-message">{message}</p>
      {error ? <div className="field-error app-dialog-error">{error}</div> : null}
    </Dialog>
  );
}
