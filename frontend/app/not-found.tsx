import Link from "next/link";
import { Button } from "@/components/ui/button";

export default function NotFoundPage() {
  return (
    <div className="flex min-h-[60vh] flex-col items-center justify-center text-center space-y-4">
      <p className="font-mono text-xs text-slate-500">404</p>
      <h2 className="text-xl font-semibold text-slate-100">Page Not Found</h2>
      <p className="max-w-md text-sm text-slate-400">
        The requested DocuStudio_AI workspace route does not exist.
      </p>
      <Link href="/">
        <Button size="sm">Return to Studio Overview</Button>
      </Link>
    </div>
  );
}
