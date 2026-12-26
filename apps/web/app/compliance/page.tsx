"use client";

import { useEffect, useMemo, useState } from "react";

import { RequireAuth } from "@/components/RequireAuth";
import { Sidebar, TopNav } from "@/components/layout/layout";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { apiJson } from "@/lib/api";

interface Framework {
  id: string;
  name: string;
  code: string;
  version?: string | null;
}

interface Engagement {
  id: string;
  name: string;
}

interface Score {
  framework: string;
  total_controls: number;
  covered_controls: number;
  coverage: number;
  open_findings: number;
  gaps: Array<{ code: string; title: string; category: string | null }>;
}

function CompliancePageInner() {
  const [frameworks, setFrameworks] = useState<Framework[]>([]);
  const [engagements, setEngagements] = useState<Engagement[]>([]);
  const [engagementId, setEngagementId] = useState<string>("");
  const [scores, setScores] = useState<Record<string, Score>>({});
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const [fw, eng] = await Promise.all([
          apiJson<Framework[]>("/api/compliance/frameworks"),
          apiJson<Engagement[]>("/api/engagements"),
        ]);
        setFrameworks(fw);
        setEngagements(eng);
        if (eng.length > 0) setEngagementId(eng[0].id);
      } catch {
        // ignore
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  useEffect(() => {
    if (!engagementId) return;
    (async () => {
      const next: Record<string, Score> = {};
      for (const fw of frameworks) {
        try {
          next[fw.id] = await apiJson<Score>(
            `/api/compliance/engagements/${engagementId}/compliance/${fw.id}`,
          );
        } catch {
          // skip frameworks that error for this engagement
        }
      }
      setScores(next);
    })();
  }, [engagementId, frameworks]);

  const totalCoverage = useMemo(() => {
    const vals = Object.values(scores);
    if (vals.length === 0) return 0;
    return vals.reduce((a, s) => a + s.coverage, 0) / vals.length;
  }, [scores]);

  return (
    <div className="min-h-screen bg-background text-foreground">
      <TopNav />
      <Sidebar />
      <main className="md:ml-64 p-4 pt-6 md:p-8">
        <div className="mb-8 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div className="space-y-1">
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              Governance
            </p>
            <h1 className="text-2xl font-semibold tracking-tight">Compliance</h1>
            <p className="text-sm text-muted-foreground">
              Framework coverage and gap analysis per engagement.
            </p>
          </div>
        </div>

        <div className="mb-4 max-w-md">
          <label
            htmlFor="engagement"
            className="mb-1 block text-sm text-muted-foreground"
          >
            Engagement
          </label>
          <select
            id="engagement"
            className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
            value={engagementId}
            onChange={(e) => setEngagementId(e.target.value)}
            disabled={loading || engagements.length === 0}
          >
            {engagements.length === 0 ? (
              <option value="">{loading ? "Loading…" : "No engagements"}</option>
            ) : (
              engagements.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.name}
                </option>
              ))
            )}
          </select>
        </div>

        <div className="mb-8 grid gap-4 md:grid-cols-3">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Frameworks</CardTitle>
            </CardHeader>
            <CardContent className="text-2xl font-semibold tracking-tight">
              {frameworks.length}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Avg coverage</CardTitle>
            </CardHeader>
            <CardContent className="text-2xl font-semibold tracking-tight">
              {Math.round(totalCoverage * 100)}%
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Open findings</CardTitle>
            </CardHeader>
            <CardContent className="text-2xl font-semibold tracking-tight">
              {Object.values(scores).reduce((a, s) => a + s.open_findings, 0)}
            </CardContent>
          </Card>
        </div>

        {loading ? (
          <div className="rounded-xl border border-border bg-card p-8 text-sm text-muted-foreground">
            Loading…
          </div>
        ) : (
          <div className="space-y-4">
            {frameworks.map((fw) => {
              const score = scores[fw.id];
              if (!score) return null;
              return (
                <Card key={fw.id}>
                  <CardHeader className="flex flex-row items-center justify-between space-y-0">
                    <div>
                      <CardTitle className="text-base">{fw.name}</CardTitle>
                      <p className="text-xs text-muted-foreground">
                        {fw.version ?? ""} · {score.covered_controls}/
                        {score.total_controls} controls covered
                      </p>
                    </div>
                    <Badge variant="outline">{Math.round(score.coverage * 100)}%</Badge>
                  </CardHeader>
                  <CardContent>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                      <div
                        className="h-full bg-primary"
                        style={{ width: `${score.coverage * 100}%` }}
                      />
                    </div>
                    {score.gaps.length > 0 && (
                      <details className="mt-3">
                        <summary className="cursor-pointer text-sm text-muted-foreground">
                          {score.gaps.length} gaps
                        </summary>
                        <ul className="mt-2 space-y-1 text-sm">
                          {score.gaps.slice(0, 10).map((g) => (
                            <li key={g.code} className="text-muted-foreground">
                              <span className="font-medium">{g.code}</span> — {g.title}
                            </li>
                          ))}
                          {score.gaps.length > 10 && (
                            <li className="text-muted-foreground">
                              …and {score.gaps.length - 10} more
                            </li>
                          )}
                        </ul>
                      </details>
                    )}
                  </CardContent>
                </Card>
              );
            })}
          </div>
        )}
      </main>
    </div>
  );
}

export default function CompliancePage() {
  return (
    <RequireAuth>
      <CompliancePageInner />
    </RequireAuth>
  );
}
