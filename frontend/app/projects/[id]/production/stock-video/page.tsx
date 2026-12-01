import { ProductionModeWorkspaceView } from "@/components/views/production-mode-workspace-view";

export default async function StockVideoProductionPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return (
    <ProductionModeWorkspaceView projectId={id} routeSlug="stock-video" />
  );
}
