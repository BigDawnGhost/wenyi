import { useRef, useState } from "react";
import { Plus } from "lucide-react";
import type { Capabilities, GlobalConfig } from "../../api/types";
import { Button } from "../../components/ui/button";
import { Card } from "../../components/ui/card";
import { EditButton } from "../../components/ui/edit-button";
import { useI18n } from "../../i18n";
import { platform, type ProviderChanges } from "../../platform";
import { LazyBoundary } from "../../routes/LazyBoundary";
import { ProviderDialog } from "./ProviderDialog";
import { object, type Document, nextId } from "./registryEdits";
import { SettingsGroupHeader } from "./SettingsSection";

export function ProviderSettings({
  llm, revision, disabled, capabilities, onSave, onRoutes,
}: {
  llm: Document;
  revision: number;
  disabled: boolean;
  capabilities?: Capabilities;
  onSave: (changes: ProviderChanges) => Promise<GlobalConfig>;
  onRoutes: (routes: Document) => void;
}) {
  const { t } = useI18n();
  const Connections = platform().capabilities.credentials?.Connections;
  const [editor, setEditor] = useState<{ id: string; creating: boolean } | null>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef<() => HTMLElement | null>(() => null);
  const edit = (id: string, focus: () => HTMLElement | null) => {
    returnFocus.current = focus;
    setEditor({ id, creating: false });
  };
  const providers = object(llm.providers);
  const add = (
    <Button ref={addButton} variant="outline" size="sm" disabled={disabled} onClick={() => {
      returnFocus.current = () => addButton.current;
      setEditor({ id: nextId("provider", Object.keys(providers)), creating: true });
    }}>
      <Plus className="h-4 w-4" aria-hidden="true" />{t("providerSettings.addApiConnection")}
    </Button>
  );
  return (
    <div className="space-y-3">
      {Connections ? (
        <LazyBoundary>
          <Connections llm={llm} revision={revision} disabled={disabled}
            defaultModels={capabilities?.default_models ?? {}}
            onSave={onSave} onRoutes={onRoutes} onEdit={edit} addButton={add} />
        </LazyBoundary>
      ) : <>
        <SettingsGroupHeader title={t("providerSettings.models")} action={add} />
        <Card className="divide-y divide-border">
          {Object.entries(providers).map(([id, raw]) => {
            const kind = String(object(raw).kind);
            return (
              <div key={id} className="space-y-2 px-4 py-3">
                <div className="flex items-center justify-between gap-3">
                  <h4 className="min-w-0 break-words text-sm font-medium">{id}
                    {kind !== id && <span className="ml-2 text-xs font-normal text-muted-foreground">{kind}</span>}
                  </h4>
                  <EditButton
                    label={t("providerSettings.editProvider", { id })}
                    disabled={disabled}
                    onClick={event => {
                      const opener = event.currentTarget;
                      edit(id, () => opener);
                    }}
                  />
                </div>
              </div>
            );
          })}
        </Card>
      </>}
      {editor && <ProviderDialog initial={{ ...editor, llm, revision }}
        returnFocus={() => {
          const target = returnFocus.current();
          return target?.isConnected ? target : addButton.current;
        }}
        capabilities={capabilities}
        onClose={() => setEditor(null)}
        onSave={onSave} />}
    </div>
  );
}
