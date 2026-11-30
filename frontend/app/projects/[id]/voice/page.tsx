import { ProjectVoiceView } from "@/components/views/project-voice-view";

export default async function ProjectVoicePage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ProjectVoiceView projectId={id} />;
}
