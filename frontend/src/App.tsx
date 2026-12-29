import { Suspense, lazy, FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  CheckSquare,
  ChevronRight,
  ExternalLink,
  ListChecks,
  LogOut,
  Menu,
  Moon,
  RefreshCw,
  Search,
  Sun,
  X,
} from "lucide-react";

import {
  Actor,
  AuditVerification,
  CostSummary,
  InvestigationRecord,
  SystemStatus,
  api,
  normalizeInvestigation,
} from "./api";
import { CommandPalette } from "./components/CommandPalette";
import { ErrorBoundary } from "./components/ErrorBoundary";
import {
  PortfolioEditor,
  PortfolioPosition,
  loadSavedPortfolios,
} from "./components/PortfolioEditor";
import { activeJobStorageKey, pollDurableJob } from "./lib/jobRecovery";
import { Skeleton } from "./components/Skeleton";
import { VeridictLockup } from "./components/VeridictLogo";
import { Alert, AlertDescription } from "./components/ui/alert";
import { Button } from "./components/ui/button";
import { NotificationsBell } from "./views/NotificationsView";

const ApproverQueueView = lazy(() =>
  import("./views/ApproverQueueView").then((m) => ({ default: m.ApproverQueueView }))
);
const AuthView = lazy(() =>
  import("./views/AuthView").then((m) => ({ default: m.AuthView }))
);
const InvestigationDetailView = lazy(() =>
  import("./views/InvestigationDetailView").then((m) => ({ default: m.InvestigationDetailView }))
);
const InvestigationsView = lazy(() =>
  import("./views/InvestigationsView").then((m) => ({ default: m.InvestigationsView }))
);
const LandingView = lazy(() =>
  import("./views/LandingView").then((m) => ({ default: m.LandingView }))
);
const SystemStatusView = lazy(() =>
  import("./views/SystemStatusView").then((m) => ({ default: m.SystemStatusView }))
);
const TraceView = lazy(() =>
  import("./views/TraceView").then((m) => ({ default: m.TraceView }))
);

function ViewFallback() {
  return (
    <div className="mx-auto w-full max-w-[1440px] space-y-4 px-6 py-10 lg:px-9">
      <Skeleton className="h-7 w-48" />
      <Skeleton className="h-4 w-80" />
      <Skeleton className="h-64 w-full" />
    </div>
  );
}

function makeIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `inv-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export const BRAND = "Veridict";
const DISCLAIMER =
  "Decision-support demonstration — not investment or trading advice.";

type View = "list" | "queue" | "detail" | "system" | "trace";
type PublicView = "landing" | "signin";

function humanError(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) return err.message;
  if (typeof err === "string" && err) return err;
  if (err && typeof err === "object") {
    const o = err as Record<string, unknown>;
    const d = o.detail ?? o.message;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map(String).join(", ");
  }
  return fallback;
}

function getInitials(label: string): string {
  const parts = label
    .trim()
    .split(/[._\-\s]+/)
    .filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return label.replace(/[^a-zA-Z0-9]/g, "").slice(0, 2).toUpperCase() || "U";
}

function useTheme(): ["light" | "dark", () => void] {
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    const saved = localStorage.getItem("veridict-theme");
    if (saved === "light" || saved === "dark") return saved;
    return window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  });
  useEffect(() => {
    const root = document.documentElement;
    root.classList.add("no-transitions");
    root.classList.toggle("dark", theme === "dark");
    localStorage.setItem("veridict-theme", theme);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", theme === "dark" ? "#09090B" : "#F7F7F8");
    const raf = window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => root.classList.remove("no-transitions"));
    });
    return () => window.cancelAnimationFrame(raf);
  }, [theme]);
  return [theme, () => setTheme((t) => (t === "dark" ? "light" : "dark"))];
}

function writeRouteHash(view: View, caseId?: string | null) {
  let hash = "#/investigations";
  if (view === "queue") hash = "#/approvals";
  else if (view === "system") hash = "#/audit";
  else if (view === "detail" && caseId) hash = `#/cases/${encodeURIComponent(caseId)}`;
  else if (view === "trace" && caseId) hash = `#/cases/${encodeURIComponent(caseId)}/trace`;
  if (window.location.hash !== hash) {
    window.location.hash = hash;
  }
}

export default function App() {
  const [theme, toggleTheme] = useTheme();
  const [publicView, setPublicView] = useState<PublicView>("landing");
  const [view, setView] = useState<View>("list");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");

  const [actor, setActor] = useState<Actor | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [items, setItems] = useState<InvestigationRecord[]>([]);
  const [selected, setSelected] = useState<InvestigationRecord | null>(null);
  const [traceInvestigationId, setTraceInvestigationId] = useState<string | null>(null);
  const [audit, setAudit] = useState<AuditVerification | null>(null);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [costs, setCosts] = useState<CostSummary | null>(null);
  const [panelErrors, setPanelErrors] = useState<Record<string, string>>({});

  const [headline, setHeadline] = useState("");
  const [portfolioName, setPortfolioName] = useState(() => {
    const saved = loadSavedPortfolios();
    return saved[0]?.name || "Primary book";
  });
  const [positions, setPositions] = useState<PortfolioPosition[]>(() => {
    const saved = loadSavedPortfolios();
    return saved[0]?.positions ?? [];
  });
  const [submitting, setSubmitting] = useState(false);
  const [jobStatus, setJobStatus] = useState<string | null>(null);
  const submitKeyRef = useRef<string | null>(null);
  const jobAbortRef = useRef<AbortController | null>(null);
  const actorRef = useRef<Actor | null>(null);
  const [pausedJobId, setPausedJobId] = useState<string | null>(null);

  useEffect(() => {
    actorRef.current = actor;
  }, [actor]);

  const openCompletedInvestigation = useCallback(
    async (invId: string | null, owner?: { actor_id: string; tenant_id: string }) => {
      // Prevent stale async callbacks from updating another user's UI after logout/switch.
      if (owner) {
        const cur = actorRef.current;
        if (!cur || cur.actor_id !== owner.actor_id || cur.tenant_id !== owner.tenant_id) {
          return;
        }
      }
      await refreshAll();
      if (owner) {
        const cur = actorRef.current;
        if (!cur || cur.actor_id !== owner.actor_id || cur.tenant_id !== owner.tenant_id) {
          return;
        }
      }
      if (!invId) return;
      const detail = await api.getInvestigation(invId).catch(() => null);
      if (owner) {
        const cur = actorRef.current;
        if (!cur || cur.actor_id !== owner.actor_id || cur.tenant_id !== owner.tenant_id) {
          return;
        }
      }
      if (detail) {
        setSelected(normalizeInvestigation(detail));
        setTraceInvestigationId(invId);
        setView("detail");
        writeRouteHash("detail", invId);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  );

  const startJobPolling = useCallback(
    async (jobId: string, owner: { actor_id: string; tenant_id: string }) => {
      const storageKey = activeJobStorageKey(owner.tenant_id, owner.actor_id);
      sessionStorage.setItem(storageKey, jobId);
      setPausedJobId(null);
      jobAbortRef.current?.abort();
      const ac = new AbortController();
      jobAbortRef.current = ac;
      const outcome = await pollDurableJob(jobId, ac.signal, {
        getJob: (id) => api.getInvestigationJob(id),
        onStatus: (label) => {
          const cur = actorRef.current;
          if (cur && cur.actor_id === owner.actor_id && cur.tenant_id === owner.tenant_id) {
            setJobStatus(label || null);
          }
        },
        onClearStored: () => sessionStorage.removeItem(storageKey),
        onComplete: async (completedId) => {
          await openCompletedInvestigation(completedId, owner);
        },
        onError: (msg) => {
          const cur = actorRef.current;
          if (cur && cur.actor_id === owner.actor_id && cur.tenant_id === owner.tenant_id) {
            setError(msg);
          }
        },
      });
      if (outcome === "paused") {
        const cur = actorRef.current;
        if (cur && cur.actor_id === owner.actor_id && cur.tenant_id === owner.tenant_id) {
          setPausedJobId(jobId);
        }
      }
    },
    [openCompletedInvestigation]
  );

  const refreshAll = useCallback(async () => {
    const results = await Promise.allSettled([
      api.listInvestigations(),
      api.verifyAudit(),
      api.systemStatus(),
      api.getCosts(),
    ]);
    const errs: Record<string, string> = {};
    const cause = (r: PromiseRejectedResult) =>
      r.reason instanceof Error ? r.reason.message : String(r.reason);
    const [inv, aud, sys, cost] = results;
        if (inv.status === "fulfilled") setItems(inv.value.items.map(normalizeInvestigation));
    else errs.investigations = cause(inv);
    if (aud.status === "fulfilled") setAudit(aud.value);
    else errs.audit = cause(aud);
    if (sys.status === "fulfilled") setStatus(sys.value);
    else errs.system = cause(sys);
    if (cost.status === "fulfilled") setCosts(cost.value);
    else errs.costs = cause(cost);
    setPanelErrors(errs);
  }, []);

  // Global Cmd/Ctrl+K command palette shortcut
  useEffect(() => {
    if (!actor) return;
    function onKey(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      } else if (e.key === "Escape" && showCreate && !paletteOpen) {
        setShowCreate(false);
        setJobStatus(null);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [actor, showCreate, paletteOpen]);

  // Keep view synced with URL hash for refresh & back/forward navigation
  useEffect(() => {
    if (!actor) return;
    function syncFromHash() {
      const h = window.location.hash;
      if (h === "#/approvals") setView("queue");
      else if (h === "#/audit") setView("system");
      else if (h.startsWith("#/cases/")) {
        const parts = h.replace("#/cases/", "").split("/");
        const id = decodeURIComponent(parts[0] || "");
        if (!id) return;
        const found = items.find((i) => i.investigation_id === id);
        if (found) {
          setSelected(found);
          setTraceInvestigationId(id);
          setView(parts[1] === "trace" ? "trace" : "detail");
        }
      } else if (h === "#/investigations" || h === "") {
        setView("list");
      }
    }
    window.addEventListener("hashchange", syncFromHash);
    return () => window.removeEventListener("hashchange", syncFromHash);
  }, [actor, items]);

  async function handleLogin(username: string, password: string) {
    setError(null);
    api.setDemoPreview(false);
    try {
      const res = await api.login(username, password);
      // Browser relies on HttpOnly session cookie + CSRF token (never reads bearer token).
      api.setTokens(res.access_token ?? null, res.csrf_token);
      setActor(res.actor);
      setView("list");
      await refreshAll();
    } catch (err) {
      setError(humanError(err, "Sign-in failed"));
    }
  }

  async function handleEnterDemo() {
    setError(null);
    api.setDemoPreview(true);
    const res = await api.login("sample", "sample");
    api.setTokens(res.access_token ?? null, res.csrf_token);
    setActor(res.actor);
    setView("list");
    await refreshAll();
  }

  async function handleLogout() {
    jobAbortRef.current?.abort();
    jobAbortRef.current = null;
    if (actor) {
      sessionStorage.removeItem(activeJobStorageKey(actor.tenant_id, actor.actor_id));
    }
    await api.logout().catch(() => undefined);
    api.setTokens(null, null);
    api.setDemoPreview(false);
    setActor(null);
    setItems([]);
    setSelected(null);
    setAudit(null);
    setStatus(null);
    setCosts(null);
    setPanelErrors({});
    setView("list");
    setMobileNavOpen(false);
    setPublicView("landing");
  }

  async function handleCreateInvestigation(e: FormEvent) {
    e.preventDefault();
    if (positions.length === 0) {
      setError("Add at least one portfolio position before running an investigation.");
      return;
    }
    setError(null);
    setSubmitting(true);
    setJobStatus("Submitting investigation job…");
    if (!submitKeyRef.current) {
      submitKeyRef.current = makeIdempotencyKey();
    }
    try {
      const submitted = await api.submitInvestigationJob({
        headline,
        portfolio_name: portfolioName.trim() || "Portfolio",
        positions,
        is_fixture: api.isDemoActive(),
        idempotency_key: submitKeyRef.current,
      });

      let invId = submitted.result_investigation_id ?? null;
      const initialStatus = submitted.status.toLowerCase();
      if (!api.isDemoActive() && initialStatus !== "succeeded" && initialStatus !== "failed") {
        submitKeyRef.current = null;
        setHeadline("");
        setShowCreate(false);
        setSubmitting(false);
        if (actor) {
          await startJobPolling(submitted.job_id, {
            actor_id: actor.actor_id,
            tenant_id: actor.tenant_id,
          });
        }
        return;
      }

      submitKeyRef.current = null;
      setHeadline("");
      setJobStatus(null);
      setShowCreate(false);
      await openCompletedInvestigation(
        invId,
        actor ? { actor_id: actor.actor_id, tenant_id: actor.tenant_id } : undefined
      );
    } catch (err) {
      setJobStatus(null);
      setError(humanError(err, "Investigation failed"));
    } finally {
      setSubmitting(false);
    }
  }

  // FE-02: Continuously recover active durable job after refresh, scoped per tenant/actor.
  useEffect(() => {
    if (!actor || api.isDemoActive()) return;
    const storageKey = activeJobStorageKey(actor.tenant_id, actor.actor_id);
    const activeJobId = sessionStorage.getItem(storageKey);
    if (!activeJobId) return;
    void startJobPolling(activeJobId, {
      actor_id: actor.actor_id,
      tenant_id: actor.tenant_id,
    });
    return () => {
      jobAbortRef.current?.abort();
    };
  }, [actor, startJobPolling]);

  async function handleSelect(id: string) {
    setError(null);
    try {
      const detail = await api.getInvestigation(id);
      setSelected(normalizeInvestigation(detail));
      setTraceInvestigationId(id);
      setView("detail");
      writeRouteHash("detail", id);
    } catch (err) {
      setError(humanError(err, "Failed to load investigation"));
    }
  }

  async function handleApproval(
    decision: "approve" | "reject" | "request_more_evidence",
    reason: string
  ) {
    if (!selected) return;
    setError(null);
    try {
      // FE-03: Stable idempotency key derived from case + decision + normalized reason (not Date.now()).
      const stableKey = `${selected.investigation_id}-${decision}-${selected.approvals.length}-${reason.trim().toLowerCase().slice(0, 32).replace(/[^a-z0-9]+/g, "_")}`;
      await api.submitApproval(selected.investigation_id, {
        decision,
        reason,
        idempotency_key: stableKey,
      });
      const updated = await api.getInvestigation(selected.investigation_id);
      setSelected(normalizeInvestigation(updated));
      await refreshAll();
    } catch (err) {
      setError(humanError(err, "Approval action failed"));
    }
  }

  async function handleBulkDecision(
    ids: string[],
    decision: "approve" | "reject",
    reason: string
  ) {
    setError(null);
    try {
      for (const id of ids) {
        const stableKey = `${id}-${decision}-bulk-${reason.trim().toLowerCase().slice(0, 32).replace(/[^a-z0-9]+/g, "_")}`;
        await api.submitApproval(id, {
          decision,
          reason,
          idempotency_key: stableKey,
        });
      }
      await refreshAll();
    } catch (err) {
      setError(humanError(err, "Bulk approval action failed"));
    }
  }

  async function handleReplay(mode: "exact" | "re_evaluate") {
    if (!selected) return;
    setError(null);
    try {
      await api.replay(selected.investigation_id, mode);
      const updated = await api.getInvestigation(selected.investigation_id);
      setSelected(normalizeInvestigation(updated));
      await refreshAll();
    } catch (err) {
      setError(humanError(err, "Replay failed"));
    }
  }

  function navigate(target: View) {
    setView(target);
    setMobileNavOpen(false);
    writeRouteHash(target, target === "detail" ? selected?.investigation_id : traceInvestigationId);
  }

  if (!actor) {
    if (publicView === "landing") {
      return (
        <ErrorBoundary>
          <Suspense fallback={<ViewFallback />}>
            <LandingView
              theme={theme}
              onToggleTheme={toggleTheme}
              onEnterDemo={handleEnterDemo}
              onSignIn={() => {
                setError(null);
                setPublicView("signin");
              }}
            />
          </Suspense>
        </ErrorBoundary>
      );
    }
    return (
      <ErrorBoundary>
        <Suspense fallback={<ViewFallback />}>
          <AuthView
            theme={theme}
            onToggleTheme={toggleTheme}
            onBackToLanding={() => setPublicView("landing")}
            onEnterDemo={handleEnterDemo}
            onLogin={handleLogin}
            error={error}
          />
        </Suspense>
      </ErrorBoundary>
    );
  }

  const pendingCount = items.filter((i) => i.outcome === "REVIEW_REQUIRED").length;
  const sampleMode = api.isDemoActive();

  const sidebarContent = (
    <>
      <div className="flex h-[56px] shrink-0 items-center justify-between border-b border-border px-5">
        <VeridictLockup size={22} />
        <button
          onClick={() => setMobileNavOpen(false)}
          className="cursor-pointer text-muted-foreground hover:text-foreground lg:hidden"
          aria-label="Close navigation"
        >
          <X className="size-4" />
        </button>
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto p-4">
        <div className="micro-label px-2.5 pb-2 pt-2">Workspace</div>
        <button
          className="nav-item"
          data-active={view === "list" || view === "detail" || view === "trace"}
          onClick={() => navigate("list")}
        >
          <ListChecks className="size-4 shrink-0" />
          <span className="truncate">Investigations</span>
          <span className="mono ml-auto text-[11px] text-muted-foreground">
            {items.length}
          </span>
        </button>

        <button
          className="nav-item"
          data-active={view === "queue"}
          onClick={() => navigate("queue")}
        >
          <CheckSquare className="size-4 shrink-0" />
          <span className="truncate">Approvals</span>
          {pendingCount > 0 && (
            <span className="mono ml-auto rounded-[4px] bg-warning/15 px-1.5 py-0.5 text-[10px] font-medium leading-none text-warning">
              {pendingCount}
            </span>
          )}
        </button>

        <div className="micro-label px-2.5 pb-2 pt-6">Governance</div>
        <button
          className="nav-item"
          data-active={view === "system"}
          onClick={() => navigate("system")}
        >
          <Activity className="size-4 shrink-0" />
          <span className="truncate">Audit &amp; System</span>
        </button>

        <button className="nav-item" onClick={handleLogout}>
          <ExternalLink className="size-4 shrink-0" />
          <span className="truncate">Public Site</span>
        </button>
      </nav>

      <div className="border-t border-border p-4">
        <div className="flex items-center gap-2.5">
          <div className="mono flex size-8 shrink-0 items-center justify-center rounded-full bg-secondary text-[11px] font-medium uppercase text-foreground">
            {getInitials(actor.username || actor.actor_id)}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-[13px] font-medium text-foreground">
              {actor.username || actor.actor_id}
            </div>
            <div className="truncate text-[11px] capitalize text-muted-foreground">
              {actor.role}
            </div>
          </div>
        </div>
        <Button
          variant="ghost"
          size="sm"
          className="mt-3 w-full justify-start px-2"
          onClick={handleLogout}
        >
          <LogOut className="size-3.5" />
          Sign out
        </Button>
      </div>
    </>
  );

  return (
    <div className="app-shell">
      {/* Desktop persistent sidebar */}
      <aside className="rail hidden lg:flex">{sidebarContent}</aside>

      {/* Mobile slide-over sidebar */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <aside className="flex h-full w-[260px] flex-col border-r border-border bg-card drawer-in">
            {sidebarContent}
          </aside>
          <button
            className="flex-1 bg-black/40"
            aria-label="Close navigation overlay"
            onClick={() => setMobileNavOpen(false)}
          />
        </div>
      )}

      {/* Main area */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Aligned 56px contextual breadcrumb topbar */}
        <header className="command-bar">
          <Button
            variant="ghost"
            size="icon"
            className="lg:hidden"
            onClick={() => setMobileNavOpen(true)}
            aria-label="Open navigation"
          >
            <Menu />
          </Button>

          <nav className="flex min-w-0 items-center gap-1.5 text-[12.5px] text-muted-foreground">
            <button
              onClick={() => navigate("list")}
              className="shrink-0 cursor-pointer hover:text-foreground"
            >
              Workspace
            </button>
            <ChevronRight className="size-3.5 shrink-0 opacity-50" />
            {view === "list" && (
              <span className="truncate font-medium text-foreground">
                Investigations
              </span>
            )}
            {view === "queue" && (
              <span className="truncate font-medium text-foreground">
                Approvals
              </span>
            )}
            {view === "system" && (
              <span className="truncate font-medium text-foreground">
                Audit &amp; System
              </span>
            )}
            {view === "detail" && selected && (
              <>
                <button
                  onClick={() => navigate("list")}
                  className="hidden shrink-0 cursor-pointer hover:text-foreground sm:inline"
                >
                  Investigations
                </button>
                <ChevronRight className="hidden size-3.5 shrink-0 opacity-50 sm:inline" />
                <span className="mono truncate font-medium text-foreground">
                  {selected.investigation_id}
                </span>
              </>
            )}
            {view === "trace" && traceInvestigationId && (
              <>
                <button
                  onClick={() => navigate("detail")}
                  className="hidden shrink-0 cursor-pointer hover:text-foreground sm:inline"
                >
                  Case Review
                </button>
                <ChevronRight className="hidden size-3.5 shrink-0 opacity-50 sm:inline" />
                <span className="truncate font-medium text-foreground">
                  Execution Trace
                </span>
              </>
            )}
          </nav>

          <div className="ml-auto flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="hidden cursor-pointer items-center gap-2 rounded-[6px] border border-border bg-background px-2.5 py-1 text-[12px] text-muted-foreground transition-colors duration-[150ms] hover:border-border-strong hover:text-foreground md:inline-flex"
              aria-label="Open command menu"
            >
              <Search className="size-3.5" />
              <span>Jump</span>
              <kbd className="mono rounded-[3px] border border-border bg-card px-1 text-[10px]">
                ⌘K
              </kbd>
            </button>
            {sampleMode && (
              <span className="hidden rounded-[5px] bg-secondary px-2 py-1 text-[11px] font-medium text-muted-foreground sm:inline-flex">
                Sample data
              </span>
            )}
            <NotificationsBell onSelectCase={handleSelect} />
            <Button
              variant="ghost"
              size="icon"
              onClick={refreshAll}
              aria-label="Refresh data"
              title="Refresh"
            >
              <RefreshCw />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              onClick={toggleTheme}
              aria-label="Toggle theme"
              title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
            >
              {theme === "dark" ? <Sun /> : <Moon />}
            </Button>
          </div>
        </header>

        {(Object.keys(panelErrors).length > 0 || error || pausedJobId) && (
          <div className="mx-auto w-full max-w-[1440px] space-y-2 px-6 pt-6 lg:px-9">
            {pausedJobId && actor && (
              <Alert>
                <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
                  <span>
                    Job <span className="mono">{pausedJobId.slice(0, 8)}</span> is still running in the background.
                  </span>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      void startJobPolling(pausedJobId, {
                        actor_id: actor.actor_id,
                        tenant_id: actor.tenant_id,
                      })
                    }
                  >
                    Resume tracking
                  </Button>
                </AlertDescription>
              </Alert>
            )}
            {Object.keys(panelErrors).length > 0 && (
              <Alert variant="destructive">
                <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
                  <span>
                    {Object.entries(panelErrors)
                      .map(([k, v]) => `${k}: ${v}`)
                      .join(" · ")}
                  </span>
                  <Button variant="outline" size="sm" onClick={refreshAll}>
                    Retry
                  </Button>
                </AlertDescription>
              </Alert>
            )}
            {error && (
              <Alert variant="destructive">
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}
          </div>
        )}

        {showCreate && view === "list" && (
          <div className="fixed inset-0 z-50 flex justify-end bg-black/40">
            <button
              type="button"
              className="flex-1 cursor-default"
              aria-label="Close new investigation"
              onClick={() => {
                setShowCreate(false);
                setJobStatus(null);
              }}
            />
            <aside
              className="drawer-in flex h-full w-full max-w-[580px] flex-col overflow-hidden overscroll-contain border-l border-border bg-card shadow-[var(--shadow-window)]"
              role="dialog"
              aria-modal="true"
              aria-label="New investigation"
            >
              <div className="flex h-[56px] shrink-0 items-center justify-between border-b border-border px-6">
                <span className="text-[14px] font-medium text-foreground">
                  New investigation
                </span>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => {
                    setShowCreate(false);
                    setJobStatus(null);
                  }}
                  aria-label="Close"
                >
                  <X />
                </Button>
              </div>
              <div className="flex-1 overflow-y-auto p-6">
                <PortfolioEditor
                  embedded
                  headline={headline}
                  onHeadlineChange={(v) => {
                    submitKeyRef.current = null;
                    setHeadline(v);
                  }}
                  portfolioName={portfolioName}
                  onPortfolioNameChange={(v) => {
                    submitKeyRef.current = null;
                    setPortfolioName(v);
                  }}
                  positions={positions}
                  onPositionsChange={(next) => {
                    submitKeyRef.current = null;
                    setPositions(next);
                  }}
                  disabled={actor.role === "viewer"}
                  submitting={submitting}
                  jobStatus={jobStatus}
                  onSubmit={handleCreateInvestigation}
                  onCancel={() => {
                    setShowCreate(false);
                    setJobStatus(null);
                  }}
                />
              </div>
            </aside>
          </div>
        )}

        <main className="flex-1 motion-view" key={view}>
          <ErrorBoundary>
            <Suspense fallback={<ViewFallback />}>
              {view === "list" && (
                <InvestigationsView
                  actor={actor}
                  items={items}
                  audit={audit}
                  status={status}
                  searchQuery={searchQuery}
                  onSearchChange={setSearchQuery}
                  onSelect={handleSelect}
                  onCreateNew={() => setShowCreate((s) => !s)}
                />
              )}

              {view === "queue" && (
                <ApproverQueueView
                  actor={actor}
                  items={items}
                  onInspect={handleSelect}
                  onBulkDecision={handleBulkDecision}
                />
              )}

              {view === "detail" && selected && (
                <InvestigationDetailView
                  actor={actor}
                  investigation={selected}
                  onBack={() => navigate("list")}
                  onApproval={handleApproval}
                  onReplay={handleReplay}
                  onShowTrace={() => {
                    setTraceInvestigationId(selected.investigation_id);
                    navigate("trace");
                  }}
                />
              )}

              {view === "trace" && traceInvestigationId && (
                <TraceView
                  investigationId={traceInvestigationId}
                  onBack={() => navigate("detail")}
                />
              )}

              {view === "system" && (
                <SystemStatusView
                  status={status}
                  audit={audit}
                  costs={costs}
                  onRefresh={refreshAll}
                  theme={theme}
                  onToggleTheme={toggleTheme}
                />
              )}
            </Suspense>
          </ErrorBoundary>
        </main>

        <footer className="legal-footer">
          <span className="truncate">{DISCLAIMER}</span>
          <span className="shrink-0 font-medium">{BRAND}</span>
        </footer>
      </div>

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        items={items}
        theme={theme}
        canCreate={actor.role !== "viewer"}
        onNavigate={(v) => navigate(v)}
        onSelectCase={handleSelect}
        onCreateNew={() => {
          navigate("list");
          setShowCreate(true);
        }}
        onToggleTheme={toggleTheme}
      />
    </div>
  );
}
