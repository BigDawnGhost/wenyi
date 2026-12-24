import { useEffect, useId, type FormEvent, type ReactNode, type Ref } from "react";
import { Button, Input, UiIcon } from "@wenyi/ui/primitives";
import { useDesktopI18n } from "./i18n";
import { updateCredentialSafety } from "./updateSafety";

/** The "press Enter" mark on the key field's submit key. */
function EnterMark() {
  return (
    <svg className="icon icon--sm" viewBox="0 0 24 24" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" fill="none">
      <path d="m9 10-5 5 5 5" />
      <path d="M20 4v7a4 4 0 0 1-4 4H4" />
    </svg>
  );
}

/** Shown in place of the field once a usable key is stored. */
export function KeyConfigured() {
  const { t } = useDesktopI18n();
  return (
    <span className="key-configured">
      <UiIcon name="check" className="icon--sm" />{t("connections.configured")}
    </span>
  );
}

/**
 * The one API key field of the settings page. A key is written only on Enter or with the submit
 * key, never while typing or on leaving the field; a refused key stays here with the reason so
 * the same form can be sent again.
 */
export function KeyEntry({
  id, name, value, onValue, pending, error, disabled = false, locked = false, onSubmit, onCancel, inputRef, children,
}: {
  id?: string;
  /** What the key belongs to; it completes the accessible names. */
  name: string;
  value: string;
  onValue: (value: string) => void;
  /** Progress text while the key is being checked or saved. */
  pending?: string | false;
  error?: string;
  disabled?: boolean;
  /** The text stays editable, but nothing can be sent yet. */
  locked?: boolean;
  onSubmit: (secret: string) => void;
  /** Present while a stored key is being replaced; Escape does the same. */
  onCancel?: () => void;
  inputRef?: Ref<HTMLInputElement>;
  /** Further keys before the field, so the field and Cancel sit in the same place on every row. */
  children?: ReactNode;
}) {
  const { t } = useDesktopI18n();
  const errorId = useId();
  const typed = value !== "";
  // Typed text would be lost by a restart, so it holds back installing an update.
  useEffect(() => {
    const draft = Symbol("key-draft");
    updateCredentialSafety(draft, typed);
    return () => updateCredentialSafety(draft, false);
  }, [typed]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const secret = value.trim();
    if (secret && !pending && !disabled && !locked) onSubmit(secret);
  };
  return (
    <div className="key-entry">
      <p role="status" className="desktop-hint">{pending}</p>
      {children}
      <form className="key-entry__form" onSubmit={submit}>
        <div className="key-entry__field">
          <Input ref={inputRef} id={id} type="password" autoComplete="off" spellCheck={false}
            className="key-entry__input"
            aria-label={t("connections.keyOf", { name })} placeholder={t("connections.paste")}
            value={value} readOnly={!!pending} disabled={disabled}
            aria-invalid={error ? true : undefined} aria-describedby={error ? errorId : undefined}
            aria-busy={pending ? true : undefined}
            onChange={event => onValue(event.target.value)}
            onKeyDown={event => { if (event.key === "Escape" && !pending) onCancel?.(); }} />
          {value.trim() && (
            <button type="submit" className="icon-button key-entry__submit"
              disabled={disabled || locked} aria-busy={pending ? true : undefined}
              aria-label={t("connections.saveKey", { name })}>
              <EnterMark />
            </button>
          )}
        </div>
        {error && <span id={errorId} role="alert" className="key-entry__error">{error}</span>}
      </form>
      {onCancel && (
        <Button size="sm" variant="ghost" disabled={!!pending} onClick={onCancel}>
          {t("connections.cancel")}
        </Button>
      )}
    </div>
  );
}
