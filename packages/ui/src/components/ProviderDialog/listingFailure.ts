import type { MessageKey } from "../../i18n";

// Provider-independent failure categories from wenyi_core.llm.errors and models.py.
const listing: Record<string, MessageKey> = {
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

// The same categories as answered by a live probe, plus the probe's own outcomes.
const probe: Record<string, MessageKey> = {
  ...listing,
  ok: "connectivity.ok",
  reachable: "connectivity.reachable",
  model_or_endpoint_not_found: "connectivity.notFound",
  invalid_request: "connectivity.invalidRequest",
};

/** Explain why a connection's model list could not be read. */
export function listingFailure(t: (key: MessageKey) => string, category: string) {
  return t(listing[category] ?? "modelList.failed");
}

/** Explain one connectivity probe result; unknown categories keep the provider's own text. */
export function probeDetail(
  t: (key: MessageKey) => string,
  result: { category: string; message: string; status_code?: number | null },
) {
  const key = probe[result.category];
  const text = key ? t(key) : result.message;
  return result.status_code ? `${text} (HTTP ${result.status_code})` : text;
}
