const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function fetchApi(path: string, options: RequestInit = {}): Promise<Response> {
  const headers = new Headers(options.headers);
  if (options.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const init: RequestInit = { ...options, headers, cache: "no-store", credentials: "include" };
  let res = await fetch(`${API_BASE_URL}${path}`, init);

  if (res.status === 401) {
    try {
      await fetch(`${API_BASE_URL}/api/auth/refresh`, {
        method: "POST",
        credentials: "include",
        cache: "no-store",
      });
      res = await fetch(`${API_BASE_URL}${path}`, { ...options, headers, cache: "no-store", credentials: "include" });
    } catch {
      // ignore
    }
  }

  return res;
}

async function fetchApiJson<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetchApi(path, options);
  if (!res.ok) {
    const error = await res.json().catch(() => ({ detail: res.statusText }));
    const detail =
      typeof error?.detail === "string"
        ? error.detail
        : Array.isArray(error?.detail)
          ? error.detail.map((d: { msg?: string }) => d?.msg).filter(Boolean).join(", ")
          : null;
    throw new Error(detail || `Request failed: ${res.status}`);
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export { fetchApiJson as apiJson, API_BASE_URL };

interface Engagement {
  id: string;
  name: string;
  mode: string;
  status: string;
  owner_id: string;
}

interface Finding {
  id: string;
  engagement_id: string;
  title: string;
  severity: string;
  status: string;
  description: string;
}

interface Run {
  id: string;
  engagement_id: string;
  tool: string;
  status: string;
  scope_warning: boolean;
}

interface Stats {
  engagements: number;
  findings: number;
  runs: number;
}

export async function getStats(): Promise<Stats> {
  try {
    return await fetchApiJson<Stats>("/api/stats");
  } catch {
    return { engagements: 0, findings: 0, runs: 0 };
  }
}

export async function getEngagements(): Promise<Engagement[]> {
  try {
    return await fetchApiJson<Engagement[]>("/api/engagements");
  } catch {
    return [];
  }
}

export async function getFindings(engagementId?: string): Promise<Finding[]> {
  if (!engagementId) return [];
  try {
    return await fetchApiJson<Finding[]>(`/api/engagements/${engagementId}/findings`);
  } catch {
    return [];
  }
}

export async function getRuns(engagementId?: string): Promise<Run[]> {
  if (!engagementId) return [];
  try {
    return await fetchApiJson<Run[]>(`/api/engagements/${engagementId}/runs`);
  } catch {
    return [];
  }
}
