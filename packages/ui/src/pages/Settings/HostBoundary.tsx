import { Component, Suspense, type ReactNode } from "react";
import { Notice } from "../../components/Notice/Notice";
import { useI18n } from "../../i18n";
import { platform } from "../../platform";

function HostFailure() {
  const { t } = useI18n();
  return <Notice>{t("globalSettings.hostFailed")}</Notice>;
}

/**
 * Slot for a host-supplied settings component: a lazy chunk suspends only its own slot, and a
 * failure stays inside it instead of taking the rest of the page (and its unsaved edits) down.
 */
export class HostBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch() {
    platform().capabilities.diagnostics?.reportRenderFailure();
  }

  render() {
    if (this.state.failed) return <HostFailure />;
    return <Suspense fallback={null}>{this.props.children}</Suspense>;
  }
}
