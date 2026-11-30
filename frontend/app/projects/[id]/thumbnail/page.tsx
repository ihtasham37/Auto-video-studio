import { ProjectThumbnailView } from "@/components/views/project-thumbnail-view";

export default async function ProjectThumbnailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ProjectThumbnailView projectId={id} />;
}
