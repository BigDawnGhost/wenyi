import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { ModelCheckResult } from "../../model/types";

export type CheckScope = "prepare" | "translate" | "review";
export const CHECK_SCOPES: CheckScope[] = ["prepare", "translate", "review"];

type Reply = { signature: string; scope: CheckScope; at: Date; result?: ModelCheckResult; error?: unknown };

/** Whole seconds an in-flight request has been open, so a slow check does not look frozen. */
function useElapsedSeconds(active: boolean): number | undefined {
  const [elapsed, setElapsed] = useState<number>();
  useEffect(() => {
    if (!active) {
      setElapsed(undefined);
      return;
    }
    const started = performance.now();
    setElapsed(0);
    const timer = window.setInterval(() => setElapsed(Math.floor((performance.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  return elapsed;
}

/**
 * Pre-flight model check of the saved configuration for one workflow. `signature` names the
 * saved configuration the answer belongs to (its YAML); once that changes the answer is dropped,
 * because it no longer describes what a run would use.
 */
export function useModelCheck(pid: string, signature: string | undefined) {
  const [scope, setScope] = useState<CheckScope>("translate");
  const [pending, setPending] = useState(false);
  const [reply, setReply] = useState<Reply>();
  const inFlight = useRef(false);
  const elapsed = useElapsedSeconds(pending);

  const run = async () => {
    if (inFlight.current || signature === undefined) return;
    inFlight.current = true;
    setPending(true);
    setReply(undefined);
    const checked = scope;
    try {
      const result = await api.checkModels(pid, checked);
      setReply({ signature, scope: checked, at: new Date(), result });
    } catch (error) {
      setReply({ signature, scope: checked, at: new Date(), error });
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  };

  return {
    scope,
    setScope,
    pending,
    elapsed,
    reply: reply && reply.signature === signature ? reply : undefined,
    run,
  };
}

export type ModelCheck = ReturnType<typeof useModelCheck>;
