"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Bot,
  Boxes,
  Cpu,
  Film,
  FolderKanban,
  LayoutDashboard,
  PlusSquare,
  Settings,
  Workflow,
  X,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { getRuntimeStateDisplay } from "@/lib/formatters";
import { StatusIndicator } from "@/components/common/status-indicator";
import type { RuntimeConnectionState } from "@/types/api";

interface NavItem {
  href: string;
  label: string;
  icon: typeof LayoutDashboard;
  badgeText?: string;
}

interface SidebarProps {
  openMobile: boolean;
  onCloseMobile: () => void;
  backendReachable: boolean;
  runtimeConnected: boolean;
  runtimeStatus?: RuntimeConnectionState | null;
  projectCount: number;
}

export function Sidebar({
  openMobile,
  onCloseMobile,
  backendReachable,
  runtimeConnected,
  runtimeStatus,
  projectCount,
}: SidebarProps) {
  const pathname = usePathname();
  const runtimeState = getRuntimeStateDisplay(
    runtimeStatus ?? (runtimeConnected ? "connected" : "not_connected")
  );

  const primaryNav: NavItem[] = [
    { href: "/", label: "Dashboard", icon: LayoutDashboard },
    {
      href: "/projects",
      label: "Projects",
      icon: FolderKanban,
      badgeText: String(projectCount),
    },
    { href: "/workflows", label: "Workflows", icon: Workflow },
    { href: "/projects/new", label: "New Project", icon: PlusSquare },
  ];

  const systemNav: NavItem[] = [
    { href: "/runtime", label: "GPU Runtime", icon: Cpu },
    { href: "/models", label: "AI Models", icon: Boxes },
    { href: "/agents", label: "AI Agents", icon: Bot },
    { href: "/settings", label: "Settings", icon: Settings },
  ];

  const isActive = (href: string) => {
    if (href === "/") return pathname === "/";
    if (href === "/projects") return pathname === "/projects";
    return pathname.startsWith(href);
  };

  const renderNavGroup = (title: string, items: NavItem[]) => (
    <div className="space-y-1">
      <p className="px-3 pb-1.5 text-xs font-medium text-slate-500">{title}</p>
      <nav aria-label={title} className="space-y-1">
        {items.map((item) => {
          const Icon = item.icon;
          const active = isActive(item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              onClick={onCloseMobile}
              className={cn(
                "flex items-center justify-between gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors whitespace-nowrap shrink-0",
                active
                  ? "bg-primary/15 text-slate-100 border border-primary/30"
                  : "text-slate-400 border border-transparent hover:bg-white/[0.04] hover:text-slate-100"
              )}
            >
              <span className="flex items-center gap-3 min-w-0">
                <Icon
                  className={cn(
                    "h-4 w-4 shrink-0",
                    active ? "text-cyan-400" : "text-slate-400"
                  )}
                  aria-hidden="true"
                />
                <span className="truncate">{item.label}</span>
              </span>
              {item.badgeText !== undefined && (
                <span className="font-mono text-xs text-slate-400 tabular-nums">
                  {item.badgeText}
                </span>
              )}
            </Link>
          );
        })}
      </nav>
    </div>
  );

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between bg-[#0B0E16] border-r border-border">
      <div className="space-y-6 p-4">
        <div className="flex items-center justify-between px-2 pt-1">
          <Link
            href="/"
            onClick={onCloseMobile}
            className="flex items-center gap-2.5 text-slate-100 whitespace-nowrap shrink-0"
          >
            <span className="flex h-8 w-8 items-center justify-center rounded-md bg-gradient-to-br from-indigo-500/25 to-cyan-500/20 border border-indigo-400/30 text-cyan-300">
              <Film className="h-4 w-4" aria-hidden="true" />
            </span>
            <span className="text-base font-semibold tracking-tight">DocuStudio_AI</span>
          </Link>

          <button
            type="button"
            onClick={onCloseMobile}
            aria-label="Close navigation menu"
            className="rounded-md p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-100 lg:hidden cursor-pointer"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="space-y-6 pt-2">
          {renderNavGroup("Studio Workspace", primaryNav)}
          {renderNavGroup("Infrastructure", systemNav)}
        </div>
      </div>

      <div className="border-t border-border p-4 space-y-2.5">
        <div className="flex items-center justify-between text-xs">
          <span className="text-slate-400">API Server</span>
          <StatusIndicator
            tone={backendReachable ? "nominal" : "neutral"}
            label={backendReachable ? "Reachable" : "Offline"}
          />
        </div>
        <div className="flex items-center justify-between text-xs">
          <span className="text-slate-400">GPU Runtime</span>
          <StatusIndicator
            tone={runtimeState.tone}
            label={runtimeState.label}
          />
        </div>
        <p className="pt-1 text-xs text-slate-500">Studio Workspace</p>
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-30 lg:block lg:w-[260px]">
        {sidebarContent}
      </aside>

      {openMobile && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/70 backdrop-blur-xs"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside className="relative z-10 w-[260px] max-w-[85vw]">{sidebarContent}</aside>
        </div>
      )}
    </>
  );
}
