"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  BackendRequestError,
  fetchHealth,
  fetchRuntimeStatus,
  fetchSystemInfo,
} from "@/lib/api-client";
import type {
  HealthResponse,
  RuntimeStatus,
  SystemInfoResponse,
} from "@/types/api";

export interface BackendConnectionSnapshot {
  loading: boolean;
  reachable: boolean;
  health: HealthResponse | null;
  systemInfo: SystemInfoResponse | null;
  runtimeStatus: RuntimeStatus | null;
  errorMessage: string | null;
  errorCode: string | null;
  lastCheckedAt: string | null;
  lastSuccessfulConnection: string | null;
  isPollingPaused: boolean;
}

const POLL_INTERVAL_MS = 15000;

export function useBackendStatus(apiBaseUrl: string, enabled = true) {
  const [snapshot, setSnapshot] = useState<BackendConnectionSnapshot>({
    loading: false,
    reachable: false,
    health: null,
    systemInfo: null,
    runtimeStatus: null,
    errorMessage: null,
    errorCode: null,
    lastCheckedAt: null,
    lastSuccessfulConnection: null,
    isPollingPaused: false,
  });

  const inFlightRef = useRef(false);

  const refresh = useCallback(async () => {
    if (!apiBaseUrl || inFlightRef.current) return;
    inFlightRef.current = true;
    setSnapshot((prev) => ({ ...prev, loading: true, errorMessage: null, errorCode: null }));

    try {
      const [health, systemEnvelope, runtimeEnvelope] = await Promise.all([
        fetchHealth(apiBaseUrl),
        fetchSystemInfo(apiBaseUrl),
        fetchRuntimeStatus(apiBaseUrl),
      ]);

      const now = new Date().toISOString();
      setSnapshot((prev) => ({
        ...prev,
        loading: false,
        reachable: true,
        health,
        systemInfo: systemEnvelope.data,
        runtimeStatus: runtimeEnvelope.data,
        errorMessage: null,
        errorCode: null,
        lastCheckedAt: now,
        lastSuccessfulConnection:
          runtimeEnvelope.data.last_successful_connection ?? now,
      }));
    } catch (error) {
      const message =
        error instanceof BackendRequestError
          ? error.message
          : "Backend service is unreachable.";
      const code =
        error instanceof BackendRequestError ? error.code : "UNREACHABLE";

      setSnapshot((prev) => ({
        ...prev,
        loading: false,
        reachable: false,
        health: null,
        systemInfo: null,
        runtimeStatus: null,
        errorMessage: message,
        errorCode: code,
        lastCheckedAt: new Date().toISOString(),
      }));
    } finally {
      inFlightRef.current = false;
    }
  }, [apiBaseUrl]);

  useEffect(() => {
    if (!enabled) return;

    void refresh();

    const handleVisibilityChange = () => {
      const hidden = document.visibilityState === "hidden";
      setSnapshot((prev) => ({ ...prev, isPollingPaused: hidden }));
      if (!hidden) {
        void refresh();
      }
    };

    const timer = window.setInterval(() => {
      if (document.visibilityState !== "hidden") {
        void refresh();
      }
    }, POLL_INTERVAL_MS);

    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [enabled, refresh]);

  return {
    ...snapshot,
    refresh,
  };
}
