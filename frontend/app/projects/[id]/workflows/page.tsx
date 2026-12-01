import { WorkflowsView } from "@/components/views/workflows-view";

export default async function ProjectWorkflowsPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <WorkflowsView initialProjectId={id} />;
}
