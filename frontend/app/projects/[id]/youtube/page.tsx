import { ProjectYouTubeView } from "@/components/views/project-youtube-view";

export default async function ProjectYouTubePage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ProjectYouTubeView projectId={id} />;
}
