import { OctagonAlert, Wrench } from "lucide-react";
import type { Diagnostics } from "@/lib/types";

export function DiagnosticsCard({ diag }: { diag: Diagnostics }) {
  return (
    <div className="space-y-3 rounded-lg border border-red-300 bg-red-50 p-4">
      <p className="flex items-start gap-2 font-semibold text-red-800">
        <OctagonAlert className="mt-0.5 size-5 shrink-0" /> {diag.summary}
      </p>
      {diag.core.length > 1 && (
        <div className="text-sm">
          <p className="font-medium text-red-900">Minimal set of rules that cannot hold together:</p>
          <ul className="ml-5 list-disc text-red-900/90">
            {diag.core.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </div>
      )}
      {diag.issues.map((i, k) => (
        <div key={k} className="rounded-md bg-white/70 p-3 text-sm">
          <p className="font-medium">
            <span className="mr-2 rounded bg-red-100 px-1.5 py-0.5 font-mono text-[10px] text-red-800">{i.code}</span>
            {i.bottleneck}
          </p>
          <ul className="mt-1.5 space-y-0.5">
            {i.fixes.map((f) => (
              <li key={f} className="flex items-start gap-1.5 text-emerald-800">
                <Wrench className="mt-0.5 size-3.5 shrink-0" /> {f}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
