import type { MessageKey } from "../../i18n";

// Provider-independent failure categories from wenyi_core.llm.errors and models.py.
const messages: Record<string, MessageKey> = {
  missing_credential: "connectivity.missingCredential",
  authentication_failed: "connectivity.authenticationFailed",
  insufficient_balance: "connectivity.insufficientBalance",
  permission_denied: "connectivity.permissionDenied",
  model_or_endpoint_not_found: "modelList.notFound",
  rate_limited: "connectivity.rateLimited",
  timeout: "connectivity.timeout",
  connection_failed: "connectivity.connectionFailed",
  provider_unavailable: "connectivity.unavailable",
  unsupported: "modelList.unsupported",
};

/** Explain why a connection's model list could not be read. */
export function listingFailure(t: (key: MessageKey) => string, category: string) {
  return t(messages[category] ?? "modelList.failed");
}
