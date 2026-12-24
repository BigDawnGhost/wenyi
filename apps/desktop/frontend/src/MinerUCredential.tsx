import { useEffect, useId, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { errorMessage } from "@wenyi/ui/connections";
import { useI18n } from "@wenyi/ui/i18n";
import { Button, Notice } from "@wenyi/ui/primitives";
import { SettingsActions, SettingsRow, SettingsRowDetail } from "@wenyi/ui/settings";
import { toast } from "@wenyi/ui/toast";
import { useDesktopI18n } from "./i18n";
import { KeyConfigured, KeyEntry } from "./KeyEntry";
import {
  clearMineruCredential,
  mineruCredentialQuery,
  saveMineruCredential,
  type MinerUCredentialStatus,
} from "./mineruCredentials";

/**
 * MinerU key row for the PDF settings section. It behaves like a provider's key: paste, Enter
 * saves, and a stored key is shown only as configured until it is replaced or removed.
 */
export function MinerUCredential() {
  const { t } = useDesktopI18n();
  const { t: shared } = useI18n();
  const queryClient = useQueryClient();
  const query = useQuery(mineruCredentialQuery);
  const field = useId();
  const row = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const replaceButton = useRef<HTMLButtonElement>(null);
  const [key, setKey] = useState("");
  const [replacing, setReplacing] = useState(false);
  const [pending, setPending] = useState<"save" | "remove">();
  const [error, setError] = useState<string>();
  // Where focus goes once the control that held it has been replaced.
  const [focus, setFocus] = useState<"replace" | "input">();
  useEffect(() => {
    if (!focus) return;
    ({ replace: replaceButton, input })[focus].current?.focus();
    setFocus(undefined);
  }, [focus]);

  const status = query.data;
  const environment = status?.mode === "environment";
  const entering = !!status && !environment && (replacing || !status.available);
  const reset = (next: "replace" | "input") => {
    setReplacing(false);
    setKey("");
    setError(undefined);
    // Never pull focus out of a field the user has already moved on to.
    if (document.activeElement === document.body || row.current?.contains(document.activeElement)) setFocus(next);
  };
  const write = async (
    action: "save" | "remove", request: () => Promise<MinerUCredentialStatus>, message: string,
  ) => {
    setPending(action);
    setError(undefined);
    try {
      // Cache only the secret-free status, never mutation variables or secrets.
      queryClient.setQueryData(mineruCredentialQuery.queryKey, await request());
      reset(action === "save" ? "replace" : "input");
    } catch {
      // The write outlives the row when the user leaves the page; its failure must still be seen.
      if (row.current) setError(message);
      else toast.error(message);
    } finally {
      setPending(undefined);
    }
  };
  const note = environment && status.available ? t("connections.environment", { name: status.environment })
    : status?.available && status.storage === "session"
      ? <span className="desktop-hint" data-tone="warning">{t("credentials.sessionHelp")}</span> : undefined;
  return (
    <SettingsRow label={t("mineru.key")} htmlFor={entering ? field : undefined} description={note}>
      <div ref={row}>
        {entering ? (
          <KeyEntry id={field} name="MinerU" inputRef={input}
            value={key} onValue={value => { setKey(value); setError(undefined); }}
            pending={pending && t(pending === "save" ? "mineru.saving" : "mineru.removing")} error={error}
            onSubmit={secret => void write("save", () => saveMineruCredential({ secret }), t("connections.saveFailed"))}
            onCancel={replacing ? () => reset("replace") : undefined}>
            {replacing && (
              <Button size="sm" variant="danger-soft" disabled={!!pending}
                onClick={() => void write("remove", clearMineruCredential, t("mineru.removeFailed"))}>
                {t("mineru.remove")}
              </Button>
            )}
          </KeyEntry>
        ) : status?.available && (
          <SettingsActions>
            <KeyConfigured />
            {!environment && (
              <Button ref={replaceButton} size="sm" onClick={() => { setReplacing(true); setFocus("input"); }}>
                {t("connections.replaceKey")}
              </Button>
            )}
          </SettingsActions>
        )}
      </div>
      {(query.error || (environment && !status.available)) && (
        <SettingsRowDetail>
          {query.error && (
            <Notice>
              <span>{errorMessage(query.error, shared)}</span>{" "}
              <Button size="sm" variant="ghost" busy={query.isFetching}
                onClick={() => void query.refetch()}>{t("credentials.refresh")}</Button>
            </Notice>
          )}
          {environment && !status.available && <Notice>{t("mineru.environmentInvalid")}</Notice>}
        </SettingsRowDetail>
      )}
    </SettingsRow>
  );
}
