"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

import { RequireAuth } from "@/components/RequireAuth";
import { Sidebar, TopNav } from "@/components/layout/layout";
import { apiJson } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Plus, Server } from "@/components/ui/icons";

interface Asset {
  id: string;
  engagement_id: string;
  ip: string | null;
  hostname: string | null;
  port: number | null;
  service: string | null;
  version: string | null;
  first_seen: string;
  last_seen: string;
}

interface Engagement {
  id: string;
  name: string;
}

export default function AssetsPage() {
  const [engagements, setEngagements] = useState<Engagement[]>([]);
  const [engagementId, setEngagementId] = useState("");
  const [assets, setAssets] = useState<Asset[]>([]);
  const [loading, setLoading] = useState(true);
  const [discover, setDiscover] = useState("");

  useEffect(() => {
    (async () => {
      try {
        const eng = await apiJson<Engagement[]>("/api/engagements");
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
    if (!engagementId) {
      setAssets([]);
      return;
    }
    (async () => {
      try {
        setAssets(await apiJson<Asset[]>(`/api/engagements/${engagementId}/assets`));
      } catch {
        setAssets([]);
      }
    })();
  }, [engagementId]);

  const doDiscover = async () => {
    if (!engagementId || !discover.trim()) return;
    try {
      await apiJson<Asset[]>(
        `/api/engagements/${engagementId}/assets/discover?targets=${encodeURIComponent(discover)}`,
        { method: "POST" },
      );
      setAssets(await apiJson<Asset[]>(`/api/engagements/${engagementId}/assets`));
      setDiscover("");
    } catch {
      // ignore
    }
  };

  return (
    <RequireAuth>
      <div className="min-h-screen bg-background text-foreground">
        <TopNav />
        <Sidebar />
        <main className="md:ml-64 p-4 pt-6 md:p-8">
          <div className="mb-8 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
            <div className="space-y-1">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Inventory</p>
              <h1 className="text-2xl font-semibold tracking-tight">Assets</h1>
              <p className="text-sm text-muted-foreground">Discovered and registered assets for the selected engagement.</p>
            </div>
            <div className="flex items-center gap-2">
              <select
                value={engagementId}
                onChange={(e) => setEngagementId(e.target.value)}
                className="h-10 rounded-md border border-input bg-background px-3 text-sm"
              >
                {engagements.map((e) => (
                  <option key={e.id} value={e.id}>{e.name}</option>
                ))}
              </select>
              <Button size="sm" onClick={doDiscover} disabled={!discover.trim()}>
                <Plus className="h-4 w-4" aria-hidden="true" />
                Discover
              </Button>
            </div>
          </div>

          <Card className="mb-6">
            <CardHeader><CardTitle className="text-base">Discover from run targets</CardTitle></CardHeader>
            <CardContent className="flex flex-col gap-2 sm:flex-row">
              <input
                value={discover}
                onChange={(e) => setDiscover(e.target.value)}
                placeholder="10.0.0.1:22, example.com:443"
                className="h-10 flex-1 rounded-md border border-input bg-background px-3 text-sm"
              />
              <Button size="sm" onClick={doDiscover} disabled={!discover.trim()}>
                <Server className="h-4 w-4" aria-hidden="true" />
                Scan targets
              </Button>
            </CardContent>
          </Card>

          {loading ? (
            <div className="rounded-xl border border-border bg-card p-8 text-sm text-muted-foreground">Loading…</div>
          ) : assets.length === 0 ? (
            <div className="rounded-xl border border-border bg-card p-8">
              <EmptyState
                icon={<Server aria-hidden="true" />}
                title="No assets"
                description="Register assets manually or discover them from run targets."
              />
            </div>
          ) : (
            <Card>
              <CardContent className="p-0">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>IP</TableHead>
                      <TableHead>Hostname</TableHead>
                      <TableHead>Port</TableHead>
                      <TableHead>Service</TableHead>
                      <TableHead>Version</TableHead>
                      <TableHead className="text-right">Last seen</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {assets.map((a) => (
                      <TableRow key={a.id}>
                        <TableCell className="font-mono text-xs">{a.ip ?? "—"}</TableCell>
                        <TableCell>{a.hostname ?? "—"}</TableCell>
                        <TableCell>{a.port ?? "—"}</TableCell>
                        <TableCell>{a.service ?? "—"}</TableCell>
                        <TableCell>{a.version ?? "—"}</TableCell>
                        <TableCell className="text-right text-xs text-muted-foreground">
                          {new Date(a.last_seen).toLocaleString()}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>
          )}
          <div className="mt-4">
            <Button asChild variant="ghost" size="sm">
              <Link href="/engagements">Manage engagements</Link>
            </Button>
          </div>
        </main>
      </div>
    </RequireAuth>
  );
}
