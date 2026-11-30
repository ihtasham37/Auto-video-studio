"use client";

import { useEffect, useState } from "react";
import {
  Check,
  Copy,
  Cpu,
  HardDrive,
  Info,
  KeyRound,
  Play,
  RefreshCw,
  ShieldAlert,
  Square,
  Terminal,
  Trash2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Select } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { StatusIndicator } from "@/components/common/status-indicator";
import { useStudio } from "@/components/layout/studio-shell";
import {
  BackendRequestError,
  pairRuntime,
  revokeRuntimeSession,
  testRuntimeConnection,
  validateHttpUrl,
} from "@/lib/api-client";
import {
  formatDurationSeconds,
  formatMemoryMb,
  formatTimestamp,
  getRuntimeProviderLabel,
  getRuntimeStateDisplay,
} from "@/lib/formatters";
import { INITIAL_RUNTIME_LOGS } from "@/lib/mock-data";
import {
  RuntimeConnectionState,
  RuntimeProvider,
  type RuntimePairResponse,
  type RuntimeTestConnectionResponse,
} from "@/types/api";
import type { RuntimeLogEntry } from "@/types/studio";

export function RuntimeView() {
  const { apiBaseUrl, backend, settings, pushToast } = useStudio();

  const [selectedProvider, setSelectedProvider] = useState<RuntimeProvider>(
    settings.preferred_provider === "kaggle"
      ? RuntimeProvider.KAGGLE
      : settings.preferred_provider === "local"
        ? RuntimeProvider.LOCAL
        : RuntimeProvider.COLAB
  );
  const [workerLabel, setWorkerLabel] = useState("");
  const [generatingToken, setGeneratingToken] = useState(false);
  const [pairingResult, setPairingResult] = useState<RuntimePairResponse | null>(null);
  const [pairingRemainingSec, setPairingRemainingSec] = useState<number>(0);
  const [copiedToken, setCopiedToken] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);

  const [externalRuntimeUrl, setExternalRuntimeUrl] = useState(
    settings.runtime_tunnel_url
  );
  const [testingExternal, setTestingExternal] = useState(false);
  const [lastTestResult, setLastTestResult] =
    useState<RuntimeTestConnectionResponse | null>(null);
  const [testError, setTestError] = useState<string | null>(null);
  const [logs, setLogs] = useState<RuntimeLogEntry[]>(INITIAL_RUNTIME_LOGS);

  const appendLog = (
    level: RuntimeLogEntry["level"],
    source: string,
    message: string
  ) => {
    setLogs((prev) => [
      {
        id: `log_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`,
        timestamp: new Date().toISOString(),
        level,
        source,
        message,
      },
      ...prev,
    ]);
  };

  useEffect(() => {
    if (!pairingResult) {
      setPairingRemainingSec(0);
      return;
    }

    const updateCountdown = () => {
      const expiresMs = new Date(pairingResult.expires_at).getTime();
      const diff = Math.max(0, Math.floor((expiresMs - Date.now()) / 1000));
      setPairingRemainingSec(diff);
    };

    updateCountdown();
    const timer = window.setInterval(updateCountdown, 1000);
    return () => window.clearInterval(timer);
  }, [pairingResult]);

  const runtime = backend.runtimeStatus;
  const sessions = runtime?.active_sessions ?? [];
  const activeSessions = sessions.filter(
    (s) =>
      s.status === RuntimeConnectionState.CONNECTED ||
      s.status === RuntimeConnectionState.RECONNECTING ||
      s.status === RuntimeConnectionState.CONNECTING
  );

  // Clear one-time pairing token from view once the matching session connects
  useEffect(() => {
    if (pairingResult && runtime?.connected && runtime.provider === pairingResult.provider) {
      setPairingResult(null);
    }
  }, [pairingResult, runtime?.connected, runtime?.provider]);

  const handleRefreshBackendStatus = async () => {
    appendLog("INFO", "status-poll", `Querying ${apiBaseUrl}/api/v1/runtime/status...`);
    await backend.refresh();
    if (backend.runtimeStatus) {
      appendLog(
        backend.runtimeStatus.connected ? "INFO" : "WARN",
        "runtime-status",
        `${backend.runtimeStatus.provider}: ${backend.runtimeStatus.diagnostic_message}`
      );
    } else if (backend.errorMessage) {
      appendLog("ERROR", "backend-api", backend.errorMessage);
    }
  };

  const handleGeneratePairingToken = async () => {
    const providerForPairing =
      selectedProvider === RuntimeProvider.NONE
        ? RuntimeProvider.COLAB
        : selectedProvider;

    if (!backend.reachable) {
      const msg =
        "FastAPI backend is offline. Start the backend before generating a pairing token.";
      appendLog("ERROR", "runtime-pairing", msg);
      pushToast("Backend required", msg, "warning");
      return;
    }

    setGeneratingToken(true);
    setCopiedToken(false);
    appendLog(
      "INFO",
      "runtime-pairing",
      `Requesting single-use pairing token for ${getRuntimeProviderLabel(providerForPairing)}...`
    );

    try {
      const response = await pairRuntime(apiBaseUrl, {
        provider: providerForPairing,
        worker_label: workerLabel.trim() || null,
      });
      setPairingResult(response.data);
      appendLog(
        "INFO",
        "runtime-pairing",
        `Issued one-time token ${response.data.token_prefix}... (TTL ${response.data.ttl_seconds}s) for ${providerForPairing}.`
      );
      pushToast(
        "Pairing token generated",
        "Copy the one-time token now. It will only be displayed once.",
        "success"
      );
      await backend.refresh();
    } catch (err) {
      const msg =
        err instanceof BackendRequestError
          ? err.message
          : "Failed to generate pairing token.";
      appendLog("ERROR", "runtime-pairing", msg);
      pushToast("Pairing failed", msg, "error");
    } finally {
      setGeneratingToken(false);
    }
  };

  const handleCopyToken = async () => {
    if (!pairingResult) return;
    try {
      await navigator.clipboard.writeText(pairingResult.pairing_token);
      setCopiedToken(true);
      pushToast("Token copied", "Paste into your notebook getpass prompt.", "info");
      window.setTimeout(() => setCopiedToken(false), 2500);
    } catch {
      pushToast(
        "Clipboard unavailable",
        "Select and copy the pairing token manually.",
        "warning"
      );
    }
  };

  const handleRevokeSession = async (sessionId?: string) => {
    if (!backend.reachable) {
      pushToast(
        "Backend required",
        "FastAPI backend must be online to revoke runtime sessions.",
        "warning"
      );
      return;
    }

    setRevokingId(sessionId ?? "__all__");
    try {
      const res = await revokeRuntimeSession(
        apiBaseUrl,
        sessionId ? { session_id: sessionId } : { revoke_all: true }
      );
      const count = res.data.revoked_count;
      appendLog(
        "WARN",
        "runtime-revoke",
        `Revoked ${count} session(s): ${res.data.revoked_session_ids.join(", ") || "none active"}.`
      );
      pushToast(
        count > 0 ? "Session revoked" : "No active session",
        count > 0
          ? "Backend session revoked. Remember to stop your Colab or Kaggle notebook cell manually."
          : "No active worker sessions needed revocation.",
        count > 0 ? "info" : "warning"
      );
      await backend.refresh();
    } catch (err) {
      const msg =
        err instanceof BackendRequestError ? err.message : "Failed to revoke session.";
      appendLog("ERROR", "runtime-revoke", msg);
      pushToast("Revocation failed", msg, "error");
    } finally {
      setRevokingId(null);
    }
  };

  const handleTestExternalConnection = async () => {
    setTestError(null);
    setLastTestResult(null);

    let validatedUrl: string;
    try {
      validatedUrl = validateHttpUrl(externalRuntimeUrl);
    } catch (err) {
      const msg =
        err instanceof BackendRequestError ? err.message : "Invalid runtime URL.";
      setTestError(msg);
      appendLog("ERROR", "url-validation", msg);
      pushToast("Invalid URL", msg, "error");
      return;
    }

    if (!backend.reachable) {
      const msg =
        "FastAPI backend is offline. Start the backend before testing external runtime URLs.";
      setTestError(msg);
      appendLog("ERROR", "runtime-probe", msg);
      pushToast("Backend required", msg, "warning");
      return;
    }

    setTestingExternal(true);
    appendLog(
      "INFO",
      "runtime-probe",
      `Dispatching POST /api/v1/runtime/test-connection for ${validatedUrl} (${selectedProvider})...`
    );

    try {
      const response = await testRuntimeConnection(apiBaseUrl, {
        connection_url: validatedUrl,
        provider: selectedProvider,
      });
      const result = response.data;
      setLastTestResult(result);

      if (result.reachable) {
        appendLog(
          "INFO",
          "runtime-probe",
          `Verified ${result.normalized_url} (HTTP ${result.http_status}, ${result.latency_ms}ms): ${result.diagnostic_message}`
        );
        pushToast(
          "Runtime endpoint reachable",
          result.diagnostic_message,
          "success"
        );
      } else {
        setTestError(result.diagnostic_message);
        appendLog(
          "WARN",
          "runtime-probe",
          `Probe unreachable (${result.normalized_url}): ${result.diagnostic_message}`
        );
        pushToast("Runtime unreachable", result.diagnostic_message, "warning");
      }

      await backend.refresh();
    } catch (err) {
      const msg =
        err instanceof BackendRequestError
          ? err.message
          : "Runtime connection probe failed.";
      setTestError(msg);
      appendLog("ERROR", "runtime-probe", msg);
      pushToast("Connection test rejected", msg, "error");
    } finally {
      setTestingExternal(false);
    }
  };

  const effectiveState = pairingResult && !runtime?.connected
    ? RuntimeConnectionState.WAITING_FOR_PAIRING
    : runtime?.runtime_status ?? RuntimeConnectionState.NOT_CONNECTED;
  const stateDisplay = getRuntimeStateDisplay(effectiveState);

  const ramPercent =
    runtime?.system_ram_total_mb && runtime.system_ram_available_mb !== null
      ? Math.round(
          ((runtime.system_ram_total_mb - runtime.system_ram_available_mb) /
            runtime.system_ram_total_mb) *
            100
        )
      : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <h2 className="text-xl font-semibold tracking-tight text-slate-100">
            GPU Runtime Management
          </h2>
          <p className="text-sm text-slate-400">
            Pair remote Google Colab or Kaggle GPU workers over authenticated outbound
            heartbeats without exposing notebook ports.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Button
            variant="outline"
            size="sm"
            onClick={() => void handleRefreshBackendStatus()}
            disabled={backend.loading}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${backend.loading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>Refresh Status</span>
          </Button>
          <Button
            size="sm"
            onClick={() => void handleGeneratePairingToken()}
            disabled={generatingToken || !backend.reachable}
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Start Runtime</span>
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void handleRevokeSession()}
            disabled={activeSessions.length === 0 || revokingId !== null}
          >
            <Square className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Stop / Disconnect</span>
          </Button>
        </div>
      </div>

      {/* Outbound Architecture & Manual Notebook Control Notice */}
      <div className="flex items-start gap-2.5 rounded-lg border border-border bg-card/80 px-4 py-3 text-xs text-slate-400">
        <Info className="mt-0.5 h-4 w-4 text-cyan-400 shrink-0" aria-hidden="true" />
        <span>
          <strong className="text-slate-200 font-medium">Outbound Worker Pairing:</strong>{" "}
          Colab and Kaggle workers initiate outbound HTTPS requests to{" "}
          <span className="font-mono text-slate-200">{apiBaseUrl}</span>. Clicking{" "}
          <span className="text-slate-200">Stop / Disconnect</span> revokes backend session
          credentials immediately; stop the notebook cell inside Colab or Kaggle manually to
          release VM quota.
        </span>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Runtime Pairing & Notebook Instructions */}
        <Card glass>
          <CardHeader>
            <div className="flex items-center justify-between gap-2">
              <CardTitle>Pair Remote GPU Worker</CardTitle>
              <KeyRound className="h-4 w-4 text-cyan-400" aria-hidden="true" />
            </div>
            <CardDescription>
              Generate a short-lived single-use pairing token via{" "}
              <span className="font-mono text-xs">POST /api/v1/runtime/pair</span>.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="pairing-provider">Compute Provider</Label>
                <Select
                  id="pairing-provider"
                  value={selectedProvider}
                  onChange={(e) =>
                    setSelectedProvider(e.target.value as RuntimeProvider)
                  }
                >
                  <option value={RuntimeProvider.COLAB}>Google Colab</option>
                  <option value={RuntimeProvider.KAGGLE}>Kaggle Notebook</option>
                  <option value={RuntimeProvider.LOCAL}>Local Worker</option>
                  <option value={RuntimeProvider.NONE}>None</option>
                </Select>
              </div>

              <div className="space-y-2">
                <Label htmlFor="worker-label">Worker Label (optional)</Label>
                <Input
                  id="worker-label"
                  value={workerLabel}
                  onChange={(e) => setWorkerLabel(e.target.value)}
                  placeholder={
                    selectedProvider === RuntimeProvider.KAGGLE
                      ? "kaggle-t4x2"
                      : "colab-gpu"
                  }
                  maxLength={80}
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <StatusIndicator
                tone={backend.reachable ? stateDisplay.tone : "error"}
                label={
                  backend.reachable ? stateDisplay.label : "Backend Offline"
                }
              />

              <Button
                size="sm"
                onClick={() => void handleGeneratePairingToken()}
                disabled={generatingToken || selectedProvider === RuntimeProvider.NONE}
              >
                <KeyRound className="h-3.5 w-3.5" aria-hidden="true" />
                <span>
                  {generatingToken ? "Generating..." : "Generate Pairing Token"}
                </span>
              </Button>
            </div>

            {pairingResult && (
              <div className="rounded-lg border border-cyan-500/35 bg-[#070B13] p-4 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-cyan-300">
                    One-Time Pairing Token ({getRuntimeProviderLabel(pairingResult.provider)})
                  </span>
                  <span className="font-mono text-xs text-amber-300 tabular-nums">
                    {pairingRemainingSec > 0
                      ? `Expires in ${formatDurationSeconds(pairingRemainingSec)}`
                      : "Token Expired"}
                  </span>
                </div>

                <div className="flex items-center gap-2">
                  <code className="flex-1 overflow-x-auto rounded border border-border bg-[#04060B] px-3 py-2 font-mono text-xs text-slate-100 select-all">
                    {pairingResult.pairing_token}
                  </code>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void handleCopyToken()}
                    aria-label="Copy pairing token"
                  >
                    {copiedToken ? (
                      <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                    ) : (
                      <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                    )}
                    <span>{copiedToken ? "Copied" : "Copy Token"}</span>
                  </Button>
                </div>

                <p className="text-[11px] text-slate-400 leading-relaxed">
                  Displayed once only. The backend stores only a cryptographic hash of this
                  token and rejects reuse after worker authentication.
                </p>

                <Separator />

                <div className="space-y-1.5 text-xs text-slate-300">
                  <p className="font-medium text-slate-200">
                    Connection Instructions (
                    {pairingResult.provider === RuntimeProvider.KAGGLE
                      ? "notebooks/DocuStudio_Kaggle.ipynb"
                      : "notebooks/DocuStudio_Colab.ipynb"}
                    )
                  </p>
                  <ol className="list-decimal list-inside space-y-1 text-slate-400">
                    {pairingResult.provider === RuntimeProvider.KAGGLE ? (
                      <li>
                        In Kaggle Settings, enable <span className="text-slate-200">Internet ON</span>{" "}
                        and select a GPU accelerator.
                      </li>
                    ) : (
                      <li>
                        In Colab, open <span className="text-slate-200">Runtime → Change runtime type</span>{" "}
                        and select a GPU accelerator.
                      </li>
                    )}
                    <li>Run the setup cell to load the shared <span className="font-mono text-slate-200">runtime_worker</span> package.</li>
                    <li>
                      Enter Backend URL <span className="font-mono text-slate-200">{apiBaseUrl}</span> and paste this token into the masked prompt.
                    </li>
                  </ol>
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Live Multi-GPU & Host Telemetry */}
        <Card glass>
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle>Hardware & Multi-GPU Telemetry</CardTitle>
              <Cpu className="h-4 w-4 text-cyan-400" aria-hidden="true" />
            </div>
            <CardDescription>
              Live worker telemetry from <span className="font-mono text-xs">{apiBaseUrl}</span>
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-2 gap-4 text-xs sm:grid-cols-3">
              <div>
                <p className="text-slate-500">Provider</p>
                <p className="mt-1 font-mono text-slate-200">
                  {runtime
                    ? getRuntimeProviderLabel(runtime.provider)
                    : "Backend Offline"}
                </p>
              </div>
              <div>
                <p className="text-slate-500">Connection State</p>
                <div className="mt-1">
                  <StatusIndicator
                    tone={backend.reachable ? stateDisplay.tone : "error"}
                    label={backend.reachable ? stateDisplay.label : "Offline"}
                  />
                </div>
              </div>
              <div>
                <p className="text-slate-500">GPU Count</p>
                <p className="mt-1 font-mono text-slate-200 tabular-nums">
                  {runtime?.gpu_count ?? 0} {runtime?.gpu_count === 1 ? "GPU" : "GPUs"}
                </p>
              </div>
              <div>
                <p className="text-slate-500">Last Heartbeat</p>
                <p className="mt-1 font-mono text-slate-300 tabular-nums">
                  {runtime?.last_heartbeat
                    ? formatTimestamp(runtime.last_heartbeat)
                    : runtime?.last_successful_connection
                      ? formatTimestamp(runtime.last_successful_connection)
                      : "None"}
                </p>
              </div>
              <div>
                <p className="text-slate-500">Session Duration</p>
                <p className="mt-1 font-mono text-slate-300 tabular-nums">
                  {runtime?.session_duration_seconds !== null &&
                  runtime?.session_duration_seconds !== undefined
                    ? formatDurationSeconds(runtime.session_duration_seconds)
                    : "—"}
                </p>
              </div>
              <div>
                <p className="text-slate-500">CUDA / PyTorch</p>
                <p className="mt-1 font-mono text-slate-300 truncate">
                  {runtime?.cuda_version || runtime?.pytorch_version
                    ? `CUDA ${runtime.cuda_version ?? "N/A"} · ${runtime.pytorch_version ?? "N/A"}`
                    : "Unavailable"}
                </p>
              </div>
            </div>

            <Separator />

            {/* Multi-GPU per-device telemetry */}
            <div className="space-y-3">
              {runtime?.gpus && runtime.gpus.length > 0 ? (
                runtime.gpus.map((gpu) => {
                  const pct =
                    gpu.total_vram_mb && gpu.used_vram_mb !== null
                      ? Math.round((gpu.used_vram_mb / gpu.total_vram_mb) * 100)
                      : 0;
                  return (
                    <div key={gpu.index} className="space-y-1.5">
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="inline-flex items-center gap-1.5 text-slate-200 font-medium truncate">
                          <HardDrive className="h-3.5 w-3.5 text-cyan-400 shrink-0" aria-hidden="true" />
                          <span className="truncate">
                            GPU {gpu.index}: {gpu.name}
                          </span>
                        </span>
                        <span className="font-mono text-slate-300 tabular-nums shrink-0">
                          {gpu.total_vram_mb
                            ? `${formatMemoryMb(gpu.used_vram_mb)} / ${formatMemoryMb(gpu.total_vram_mb)}`
                            : "VRAM unavailable"}
                        </span>
                      </div>
                      <Progress value={pct} />
                    </div>
                  );
                })
              ) : (
                <div className="rounded-md border border-border bg-background/60 px-3 py-2.5 text-xs text-slate-400">
                  {runtime?.connected
                    ? "Worker connected in CPU-only mode (0 CUDA GPUs detected)."
                    : "No remote GPU telemetry attached yet."}
                </div>
              )}

              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-400">System RAM (Available / Total)</span>
                  <span className="font-mono text-slate-300 tabular-nums">
                    {runtime?.system_ram_total_mb
                      ? `${formatMemoryMb(runtime.system_ram_available_mb)} free / ${formatMemoryMb(
                          runtime.system_ram_total_mb
                        )}`
                      : "Unavailable"}
                  </span>
                </div>
                <Progress value={ramPercent} />
              </div>
            </div>

            <p className="text-xs text-slate-400 leading-relaxed">
              {runtime?.diagnostic_message ??
                backend.errorMessage ??
                "Start the FastAPI backend to monitor runtime worker sessions."}
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Multi-Session Management */}
      <Card glass>
        <CardHeader>
          <CardTitle>Runtime Worker Sessions</CardTitle>
          <CardDescription>
            Active and recent worker sessions persisted across backend restarts.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {sessions.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-500">
              No worker sessions recorded yet. Generate a pairing token above to connect Colab
              or Kaggle.
            </p>
          ) : (
            <div className="divide-y divide-border">
              {sessions.map((session) => {
                const sDisplay = getRuntimeStateDisplay(session.status);
                const canRevoke =
                  session.status === RuntimeConnectionState.CONNECTED ||
                  session.status === RuntimeConnectionState.RECONNECTING ||
                  session.status === RuntimeConnectionState.CONNECTING;
                const gpuSummary =
                  session.hardware.gpu_count > 0
                    ? session.hardware.gpus.map((g) => g.name).join(", ")
                    : "CPU-only";

                return (
                  <div
                    key={session.session_id}
                    className="flex flex-col gap-3 py-3.5 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2.5">
                        <span className="text-sm font-medium text-slate-100">
                          {session.worker_label}
                        </span>
                        <span className="font-mono text-xs text-slate-400">
                          {getRuntimeProviderLabel(session.provider)}
                        </span>
                        <StatusIndicator tone={sDisplay.tone} label={sDisplay.label} />
                      </div>
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-400 font-mono tabular-nums">
                        <span>ID: {session.session_id}</span>
                        <span>
                          GPUs ({session.hardware.gpu_count}): {gpuSummary}
                        </span>
                        <span>Duration: {formatDurationSeconds(session.duration_seconds)}</span>
                        <span>Heartbeat: {formatTimestamp(session.last_heartbeat)}</span>
                      </div>
                    </div>

                    {canRevoke && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => void handleRevokeSession(session.session_id)}
                        disabled={revokingId === session.session_id}
                        className="shrink-0"
                      >
                        <ShieldAlert className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                        <span>
                          {revokingId === session.session_id
                            ? "Revoking..."
                            : "Revoke Session"}
                        </span>
                      </Button>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {/* External Endpoint Probe & Logs */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card glass>
          <CardHeader>
            <CardTitle>External Runtime Endpoint Probe</CardTitle>
            <CardDescription>
              Optional health check against a public HTTPS endpoint via{" "}
              <span className="font-mono text-xs">
                POST /api/v1/runtime/test-connection
              </span>
              .
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="runtime-url">External Runtime URL</Label>
              <Input
                id="runtime-url"
                type="url"
                value={externalRuntimeUrl}
                onChange={(e) => setExternalRuntimeUrl(e.target.value)}
                placeholder="https://your-runtime-endpoint.example"
                className="font-mono text-xs"
              />
              <p className="text-[11px] text-slate-500">
                Private, loopback, and metadata IP addresses are blocked by backend policy.
              </p>
            </div>

            {testError && (
              <p role="alert" className="text-xs font-medium text-red-400">
                {testError}
              </p>
            )}

            {lastTestResult && (
              <div className="rounded-md border border-border bg-background/70 p-3 text-xs space-y-1">
                <div className="flex items-center justify-between">
                  <StatusIndicator
                    tone={lastTestResult.reachable ? "nominal" : "warning"}
                    label={
                      lastTestResult.reachable
                        ? `Reachable (HTTP ${lastTestResult.http_status})`
                        : "Unreachable"
                    }
                  />
                  {lastTestResult.latency_ms !== null && (
                    <span className="font-mono text-slate-400 tabular-nums">
                      {lastTestResult.latency_ms} ms
                    </span>
                  )}
                </div>
                <p className="text-slate-300">{lastTestResult.diagnostic_message}</p>
              </div>
            )}

            <div className="flex justify-end">
              <Button
                variant="outline"
                size="sm"
                onClick={() => void handleTestExternalConnection()}
                disabled={testingExternal}
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${testingExternal ? "animate-spin" : ""}`}
                  aria-hidden="true"
                />
                <span>Test Connection</span>
              </Button>
            </div>
          </CardContent>
        </Card>

        <Card glass>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
            <div className="space-y-1">
              <CardTitle className="flex items-center gap-2 text-base">
                <Terminal className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>Runtime Diagnostic Logs</span>
              </CardTitle>
              <CardDescription className="text-xs">
                Pairing events, heartbeats, revocations, and URL probe checks.
              </CardDescription>
            </div>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setLogs([])}
              disabled={logs.length === 0}
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Clear</span>
            </Button>
          </CardHeader>
          <CardContent>
            {logs.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-500">
                No diagnostic events logged in this session.
              </p>
            ) : (
              <div className="max-h-56 overflow-y-auto rounded-md border border-border bg-[#06080D] p-3 font-mono text-xs space-y-2">
                {logs.map((entry) => (
                  <div
                    key={entry.id}
                    className="flex flex-col gap-1 sm:flex-row sm:items-baseline sm:gap-3"
                  >
                    <span className="text-slate-500 tabular-nums shrink-0">
                      {entry.timestamp.slice(11, 19)}Z
                    </span>
                    <span
                      className={`shrink-0 font-semibold ${
                        entry.level === "ERROR"
                          ? "text-red-400"
                          : entry.level === "WARN"
                            ? "text-amber-400"
                            : "text-cyan-400"
                      }`}
                    >
                      [{entry.level}]
                    </span>
                    <span className="text-slate-400 shrink-0">{entry.source}:</span>
                    <span className="text-slate-200 break-words">{entry.message}</span>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
