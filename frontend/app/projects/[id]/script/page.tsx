import { ProjectScriptView } from "@/components/views/project-script-view";

export default async function ProjectScriptPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ProjectScriptView projectId={id} />;
}
