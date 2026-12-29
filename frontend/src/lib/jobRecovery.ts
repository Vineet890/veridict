/**
 * FE-02: Pure helpers for tenant- and actor-scoped durable job recovery and
 * bounded exponential backoff polling across refreshes and transient errors.
 */

export type JobTerminalState = "succeeded" | "completed" | "failed" | "cancelled" | "canceled" | "requires_recovery";

export function activeJobStorageKey(tenantId: string, actorId: string): string {
  return `veridict-active-job:${tenantId}:${actorId}`;
}

export function classifyJobStatus(status: string): "terminal_ok" | "terminal_err" | "active" {
  const s = status.trim().toLowerCase();
  if (s === "succeeded" || s === "completed") return "terminal_ok";
  if (s === "failed" || s === "cancelled" || s === "canceled" || s === "requires_recovery") {
    return "terminal_err";
  }
  return "active";
}

export function nextBackoffMs(attempt: number, baseMs = 1000, maxMs = 8000): number {
  const exp = Math.min(Math.max(0, attempt), 10);
  return Math.min(maxMs, baseMs * 2 ** exp);
}

export interface JobPollDeps {
  getJob: (jobId: string) => Promise<{ status: string; result_investigation_id?: string | null; error?: string | null }>;
  onStatus: (label: string) => void;
  onComplete: (investigationId: string | null) => Promise<void> | void;
  onError: (message: string) => void;
  onClearStored: () => void;
  sleep?: (ms: number) => Promise<void>;
  maxForegroundPolls?: number;
  baseBackoffMs?: number;
  maxBackoffMs?: number;
}

/**
 * Polls continuously until a terminal state, cancellation, or foreground poll budget.
 * CRITICAL: Does NOT clear stored job ID on transient network errors or when the
 * foreground poll budget pauses, so refresh/resume keeps tracking the durable job.
 */
export async function pollDurableJob(
  jobId: string,
  signal: AbortSignal,
  deps: JobPollDeps
): Promise<"completed" | "failed" | "paused" | "aborted"> {
  const sleep = deps.sleep ?? ((ms) => new Promise((r) => setTimeout(r, ms)));
  const maxPolls = deps.maxForegroundPolls ?? 120;
  let errorStreak = 0;

  for (let i = 0; i < maxPolls; i++) {
    if (signal.aborted) return "aborted";
    try {
      const job = await deps.getJob(jobId);
      if (signal.aborted) return "aborted";
      errorStreak = 0;
      const cls = classifyJobStatus(job.status);
      const st = job.status.toLowerCase();
      if (cls === "terminal_ok") {
        deps.onClearStored();
        deps.onStatus("");
        await deps.onComplete(job.result_investigation_id ?? null);
        return "completed";
      }
      if (cls === "terminal_err") {
        deps.onClearStored();
        deps.onStatus("");
        deps.onError(job.error || `Investigation job ${st}`);
        return "failed";
      }
      deps.onStatus(`Job ${jobId.slice(0, 8)} · ${st}…`);
      await sleep(deps.baseBackoffMs ?? 1000);
    } catch {
      if (signal.aborted) return "aborted";
      errorStreak += 1;
      const delay = nextBackoffMs(errorStreak - 1, deps.baseBackoffMs ?? 1000, deps.maxBackoffMs ?? 8000);
      deps.onStatus(`Job ${jobId.slice(0, 8)} · reconnecting (${delay / 1000}s)…`);
      await sleep(delay);
    }
  }
  // Preserve stored job ID so user can resume polling on refresh without losing track.
  deps.onStatus(`Job ${jobId.slice(0, 8)} still running — refresh to continue tracking.`);
  return "paused";
}
