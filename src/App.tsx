/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { StudioShell } from "@/components/layout/studio-shell";
import { AgentsView } from "@/components/views/agents-view";
import { DashboardView } from "@/components/views/dashboard-view";
import { ModelsView } from "@/components/views/models-view";
import { NewProjectView } from "@/components/views/new-project-view";
import { ProjectDetailView } from "@/components/views/project-detail-view";
import { ProjectEditorView } from "@/components/views/project-editor-view";
import { ProjectScriptView } from "@/components/views/project-script-view";
import { ProjectThumbnailView } from "@/components/views/project-thumbnail-view";
import { ProjectVisualView } from "@/components/views/project-visual-view";
import { ProjectVoiceView } from "@/components/views/project-voice-view";
import { ProjectYouTubeView } from "@/components/views/project-youtube-view";
import { ProjectsView } from "@/components/views/projects-view";
import { RuntimeView } from "@/components/views/runtime-view";
import { SettingsView } from "@/components/views/settings-view";
import { WorkflowsView } from "@/components/views/workflows-view";
import { PreviewRouterProvider, usePathname } from "./next-shim";

function ActiveRouteView() {
  const pathname = usePathname();

  if (pathname.startsWith("/projects/") && pathname !== "/projects/new") {
    const rest = pathname.slice("/projects/".length);
    const segments = rest.split("/").filter(Boolean);
    const projectId = segments[0] ? decodeURIComponent(segments[0]) : "";
    if (projectId && segments[1] === "workflows") {
      return <WorkflowsView initialProjectId={projectId} />;
    }
    if (projectId && segments[1] === "script") {
      return <ProjectScriptView projectId={projectId} />;
    }
    if (projectId && segments[1] === "voice") {
      return <ProjectVoiceView projectId={projectId} />;
    }
    if (projectId && segments[1] === "visual") {
      return <ProjectVisualView projectId={projectId} />;
    }
    if (projectId && segments[1] === "editor") {
      return <ProjectEditorView projectId={projectId} />;
    }
    if (projectId && segments[1] === "thumbnail") {
      return <ProjectThumbnailView projectId={projectId} />;
    }
    if (projectId && segments[1] === "youtube") {
      return <ProjectYouTubeView projectId={projectId} />;
    }
    if (projectId && segments.length === 1) {
      return <ProjectDetailView projectId={projectId} />;
    }
  }

  switch (pathname) {
    case "/projects":
      return <ProjectsView />;
    case "/projects/new":
      return <NewProjectView />;
    case "/workflows":
      return <WorkflowsView />;
    case "/runtime":
      return <RuntimeView />;
    case "/models":
      return <ModelsView />;
    case "/agents":
      return <AgentsView />;
    case "/settings":
      return <SettingsView />;
    case "/":
    default:
      return <DashboardView />;
  }
}

export default function App() {
  return (
    <PreviewRouterProvider>
      <StudioShell>
        <ActiveRouteView />
      </StudioShell>
    </PreviewRouterProvider>
  );
}
