import type { desktopComponents } from "@wenyi/shared-schema";
import { request } from "./transport";
import { guardCredentialWrite } from "./updateSafety";

export type MinerUCredentialStatus = desktopComponents["schemas"]["MinerUCredentialStatus"];

const endpoint = "/desktop/external-credentials/mineru";
export const mineruCredentialQuery = {
  queryKey: ["external-credentials", "mineru"],
  queryFn: () => request<MinerUCredentialStatus>(endpoint),
  retry: false,
  refetchOnWindowFocus: false,
  refetchOnReconnect: false,
} as const;

export function saveMineruCredential(body: { secret: string }) {
  return guardCredentialWrite(() => request<MinerUCredentialStatus>(endpoint, {
    method: "PUT",
    body: JSON.stringify(body),
  }));
}

export function clearMineruCredential() {
  return guardCredentialWrite(() => request<MinerUCredentialStatus>(endpoint, {
    method: "PUT",
    body: JSON.stringify({ clear: true }),
  }));
}
