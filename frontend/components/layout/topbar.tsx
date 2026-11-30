"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { FolderDown, Link2, Menu, Plus, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { StatusIndicator } from "@/components/common/status-indicator";

const ROUTE_TITLES: Record<string, string> = {
  "/": "Studio Dashboard",
  "/projects": "Production Projects",
  "/projects/new": "New Project Wizard",
  "/workflows": "Workflow Orchestration",
  "/runtime": "GPU Runtime",
  "/models": "GPU & AI Model Manager",
  "/agents": "AI Pipeline Agents",
  "/settings": "Studio Settings",
};

interface TopbarProps {
  onOpenMobileMenu: () => void;
  backendReachable: boolean;
  loading: boolean;
  onRefreshStatus: () => void;
  connectBarOpen: boolean;
  onToggleConnectBar: () => void;
  isDesktop?: boolean;
  vaultSyncing?: boolean;
  onQuickVaultSync?: () => void;
}

export function Topbar({
  onOpenMobileMenu,
  backendReachable,
  loading,
  onRefreshStatus,
  connectBarOpen,
  onToggleConnectBar,
  isDesktop = false,
  vaultSyncing = false,
  onQuickVaultSync,
}: TopbarProps) {
  const pathname = usePathname();
  const pageTitle =
    ROUTE_TITLES[pathname] ??
    (pathname.endsWith("/script")
      ? "Script Generation Studio"
      : pathname.endsWith("/voice")
        ? "Voice & Audio Studio"
        : pathname.endsWith("/visual")
          ? "Visual Generation Studio"
          : pathname.endsWith("/editor")
            ? "Video Editor Studio"
            : pathname.endsWith("/thumbnail")
              ? "Thumbnail Designer Studio"
              : pathname.endsWith("/youtube")
                ? "YouTube Publishing Studio"
                : pathname.endsWith("/workflows")
                  ? "Project Workflow Orchestration"
                  : pathname.startsWith("/projects/")
                    ? "Project Details & Recovery"
                    : "Studio Workspace");

  return (
    <header className="sticky top-0 z-20 flex h-16 items-center justify-between gap-4 border-b border-border bg-[#080A10]/85 px-4 backdrop-blur-md sm:px-6 lg:px-8">
      <div className="flex items-center gap-3 min-w-0">
        <button
          type="button"
          onClick={onOpenMobileMenu}
          aria-label="Open navigation menu"
          className="inline-flex h-10 w-10 items-center justify-center rounded-md border border-border text-slate-300 hover:bg-slate-800 lg:hidden shrink-0 cursor-pointer"
        >
          <Menu className="h-4 w-4" aria-hidden="true" />
        </button>

        <div className="flex items-center gap-2 text-sm min-w-0">
          <span className="hidden sm:inline text-slate-500 whitespace-nowrap">
            DocuStudio_AI
          </span>
          <span className="hidden sm:inline text-slate-600" aria-hidden="true">
            /
          </span>
          <h1 className="font-semibold text-slate-100 truncate">{pageTitle}</h1>
        </div>
      </div>

      <div className="flex items-center gap-3 shrink-0">
        <div className="hidden md:flex items-center gap-2.5">
          <StatusIndicator
            tone={loading ? "loading" : backendReachable ? "nominal" : "neutral"}
            label={
              loading
                ? "Checking API"
                : backendReachable
                  ? "Backend Online"
                  : "Backend Offline"
            }
          />
          <Button
            variant={connectBarOpen || !backendReachable ? "outline" : "ghost"}
            size="sm"
            onClick={onToggleConnectBar}
            aria-label="Paste Kaggle or Backend URL"
          >
            <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{backendReachable ? "Kaggle URL" : "Connect URL"}</span>
          </Button>
          {isDesktop && backendReachable && onQuickVaultSync && (
            <Button
              variant="ghost"
              size="sm"
              onClick={onQuickVaultSync}
              disabled={vaultSyncing}
              aria-label="Sync projects to Laptop Documents folder"
            >
              <FolderDown
                className={`h-3.5 w-3.5 ${vaultSyncing ? "animate-pulse text-amber-400" : ""}`}
                aria-hidden="true"
              />
              <span>{vaultSyncing ? "Syncing..." : "Save to Laptop"}</span>
            </Button>
          )}
          <Button
            variant="ghost"
            size="sm"
            onClick={onRefreshStatus}
            disabled={loading}
            aria-label="Refresh backend connection status"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>Refresh</span>
          </Button>
        </div>

        <Link href="/projects/new">
          <Button size="sm">
            <Plus className="h-4 w-4" aria-hidden="true" />
            <span>New Project</span>
          </Button>
        </Link>
      </div>
    </header>
  );
}
