"use client";

import { useCallback, useEffect, useState } from "react";
import {
  BackendRequestError,
  DEFAULT_API_BASE_URL,
  validateHttpUrl,
} from "@/lib/api-client";

const STORAGE_KEY = "docustudio_api_base_url";

export function useApiConfig() {
  const [apiBaseUrl, setApiBaseUrl] = useState<string>(DEFAULT_API_BASE_URL);
  const [isLoaded, setIsLoaded] = useState(false);

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved && saved.trim()) {
        setApiBaseUrl(validateHttpUrl(saved));
      }
    } catch {
      // Fall back to default URL if localStorage or stored URL is invalid
    } finally {
      setIsLoaded(true);
    }
  }, []);

  const updateApiBaseUrl = useCallback(
    (nextUrl: string): { ok: true; url: string } | { ok: false; error: string } => {
      try {
        const normalized = validateHttpUrl(nextUrl);
        setApiBaseUrl(normalized);
        try {
          window.localStorage.setItem(STORAGE_KEY, normalized);
        } catch {
          // Ignore storage write errors
        }
        return { ok: true, url: normalized };
      } catch (err) {
        const message =
          err instanceof BackendRequestError
            ? err.message
            : "Invalid backend URL.";
        return { ok: false, error: message };
      }
    },
    []
  );

  const resetApiBaseUrl = useCallback(() => {
    setApiBaseUrl(DEFAULT_API_BASE_URL);
    try {
      window.localStorage.removeItem(STORAGE_KEY);
    } catch {
      // Ignore storage remove failures
    }
  }, []);

  return {
    apiBaseUrl,
    defaultApiBaseUrl: DEFAULT_API_BASE_URL,
    isLoaded,
    updateApiBaseUrl,
    resetApiBaseUrl,
  };
}
