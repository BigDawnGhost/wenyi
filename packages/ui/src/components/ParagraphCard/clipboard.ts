import { translate, type MessageKey } from "../../i18n";
import { toast } from "../Toast/Toast";

/**
 * Copy text with the Clipboard API and report the outcome as a toast. Hosts without clipboard
 * access (insecure origins, denied permission) get a hint to copy by keyboard instead.
 */
export async function copyWithToast(text: string, success: MessageKey): Promise<boolean> {
  try {
    if (!navigator.clipboard?.writeText) throw new Error("Clipboard unavailable");
    await navigator.clipboard.writeText(text);
    toast.success(translate(success));
    return true;
  } catch {
    toast.error(translate("proofreading.copyFailed"));
    return false;
  }
}
