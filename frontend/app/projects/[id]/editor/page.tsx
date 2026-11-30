import { ProjectEditorView } from "@/components/views/project-editor-view";

export default async function ProjectEditorPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ProjectEditorView projectId={id} />;
}
