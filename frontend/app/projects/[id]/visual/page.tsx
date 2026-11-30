import { ProjectVisualView } from "@/components/views/project-visual-view";

export default async function ProjectVisualPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ProjectVisualView projectId={id} />;
}
