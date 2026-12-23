import { Component, type ReactNode } from "react";
import { useI18n } from "../../i18n";
import { platform } from "../../platform";
import { Button } from "../Button/Button";
import { UiIcon } from "../UiIcon/UiIcon";
import "./SheetErrorBoundary.css";

/** What a failed sheet shows: the failure, a reload, and the host's diagnostics export if any. */
function SheetFailure() {
  const { t } = useI18n();
  const ExportDiagnostics = platform().capabilities.diagnostics?.ExportButton;
  return (
    <div className="view sheet-failure" role="alert">
      <div className="sheet-failure__body">
        <UiIcon name="alert" />
        <p className="sheet-failure__text">{t("runtime.pageFailed")}</p>
        <Button variant="outline" size="sm" icon={<UiIcon name="refresh" className="icon--sm" />} onClick={() => window.location.reload()}>
          {t("runtime.reload")}
        </Button>
        {ExportDiagnostics ? <ExportDiagnostics /> : null}
      </div>
    </div>
  );
}

type Props = {
  /** Changing the key clears a caught failure, e.g. switching view or project. */
  resetKey: string;
  children: ReactNode;
};

/**
 * Confines a render failure to the project sheet so the titlebar and sidebar stay usable. The host
 * is told that a failure happened (no error object or user text crosses that hook).
 */
export class SheetErrorBoundary extends Component<Props, { failed: boolean; resetKey: string }> {
  state = { failed: false, resetKey: this.props.resetKey };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  static getDerivedStateFromProps(props: Props, state: { failed: boolean; resetKey: string }) {
    return props.resetKey !== state.resetKey ? { failed: false, resetKey: props.resetKey } : null;
  }

  componentDidCatch() {
    platform().capabilities.diagnostics?.reportRenderFailure();
  }

  render() {
    return this.state.failed ? <SheetFailure /> : this.props.children;
  }
}
