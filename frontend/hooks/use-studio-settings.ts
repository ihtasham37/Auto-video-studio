"use client";

import { useCallback, useEffect, useState } from "react";
import { DEFAULT_STUDIO_SETTINGS } from "@/lib/mock-data";
import type { StudioSettings } from "@/types/studio";

const SETTINGS_STORAGE_KEY = "docustudio_studio_settings_v1";

export function useStudioSettings() {
  const [settings, setSettings] = useState<StudioSettings>(DEFAULT_STUDIO_SETTINGS);
  const [isLoaded, setIsLoaded] = useState(false);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(SETTINGS_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<StudioSettings>;
        setSettings({ ...DEFAULT_STUDIO_SETTINGS, ...parsed });
      }
    } catch {
      // Ignore invalid local storage
    } finally {
      setIsLoaded(true);
    }
  }, []);

  const saveSettings = useCallback((next: StudioSettings) => {
    setSettings(next);
    try {
      window.localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage write errors
    }
  }, []);

  const resetSettings = useCallback(() => {
    setSettings(DEFAULT_STUDIO_SETTINGS);
    try {
      window.localStorage.removeItem(SETTINGS_STORAGE_KEY);
    } catch {
      // Ignore storage remove errors
    }
  }, []);

  return {
    settings,
    isLoaded,
    saveSettings,
    resetSettings,
  };
}
