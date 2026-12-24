import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { errorMessage } from "@wenyi/ui/connections";
import { useI18n } from "@wenyi/ui/i18n";
import type { CredentialFieldProps } from "@wenyi/ui/platform";
import { Button, Notice, PasswordInput } from "@wenyi/ui/primitives";
import { credentialQuery, readCredential } from "./credentials";
import { updateCredentialSafety } from "./updateSafety";
import { useDesktopI18n } from "./i18n";

/**
 * API key field of the provider dialog. A saved manual key is loaded into the field
 * masked with dots; the eye key reveals it. Unsaved edits belong to the dialog.
 */
export function DesktopCredential({ connection, storedConnection, edit, onEdit }: CredentialFieldProps) {
  const { t } = useDesktopI18n();
  const { t: shared } = useI18n();
  const credentials = useQuery(credentialQuery);
  const status = storedConnection ? credentials.data?.[storedConnection] : undefined;
  const [stored, setStored] = useState<{ id: string; value: string }>();
  const manual = status?.mode === "manual" && status.available;
  // Load the stored key once per connection so the field shows it masked.
  useEffect(() => {
    if (!storedConnection || !manual) return;
    let active = true;
    readCredential(storedConnection)
      .then(value => { if (active) setStored({ id: storedConnection, value }); })
      // An unreadable saved key must not block entering a replacement.
      .catch(() => { if (active) setStored(undefined); });
    return () => { active = false; };
  }, [storedConnection, manual]);
  const hasEdit = edit !== undefined;
  useEffect(() => {
    const field = Symbol("provider-key");
    updateCredentialSafety(field, hasEdit);
    return () => updateCredentialSafety(field, false);
  }, [hasEdit]);
  const savedValue = manual && stored?.id === storedConnection ? stored?.value : undefined;
  const placeholder = edit === undefined && status?.mode === "environment" && status.available
    ? t("credentials.environmentPlaceholder", { name: status.environment || "" })
    : status && !status.requires_key
      ? t("credentials.notRequired")
      : t("credentials.placeholder");
  const inputId = `credential-secret-${connection}`;
  const hintId = `${inputId}-hint`;
  const session = manual && status.storage === "session";
  return (
    <div className="provider-field desktop-credential">
      <label className="provider-field__label" htmlFor={inputId}>{t("credentials.key")}</label>
      <PasswordInput
        id={inputId}
        value={edit ?? savedValue ?? ""}
        placeholder={placeholder}
        aria-describedby={session ? hintId : undefined}
        onChange={({ target: { value } }) => onEdit(value === savedValue ? undefined : value)}
      />
      {session && <span id={hintId} className="desktop-hint" data-tone="warning">{t("credentials.sessionHelp")}</span>}
      {credentials.error && (
        <Notice>
          <span>{errorMessage(credentials.error, shared)}</span>{" "}
          <Button size="sm" variant="ghost" busy={credentials.isFetching}
            onClick={() => void credentials.refetch()}>{t("credentials.refresh")}</Button>
        </Notice>
      )}
    </div>
  );
}
