const BASE = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`${res.status}: ${body}`);
  }
  return res.json();
}

// ── Simulations ─────────────────────────────────────────────────────────────

export interface SimulationInfo {
  id: string;
  name: string;
  description: string;
  config: Record<string, any> | null;
  created_at: string | null;
  updated_at: string | null;
}

export const listSimulations = () =>
  request<SimulationInfo[]>("/simulations");

export const getSimulation = (name: string) =>
  request<SimulationInfo>(`/simulations/${encodeURIComponent(name)}`);

export const deleteSimulation = (name: string) =>
  request<{ name: string; status: string }>(
    `/simulations/${encodeURIComponent(name)}`,
    { method: "DELETE" }
  );

export const uploadSimulation = async (yamlContent: string) =>
  request<SimulationInfo>("/simulations", {
    method: "POST",
    body: JSON.stringify({ config_yaml: yamlContent }),
  });

// ── Runs ────────────────────────────────────────────────────────────────────

export interface AssertionResult {
  assertion_type: string;
  scope: string;
  passed: boolean;
  message: string;
  detail: Record<string, any>;
}

export interface RunReport {
  status: string;
  duration_seconds: number;
  assertion_results: AssertionResult[];
  deployment_health: Record<string, { initialized: boolean }>;
  discovery_results: { matches_found: number; incompatible: number };
  topic_stats: Record<string, { sent: number; received: number; lost: number; loss_percent: number }>;
  qos_events: {
    matched: { topic: string; endpoint: string; message: string }[];
    incompatible: { topic: string; endpoint: string; message: string }[];
  };
  errors: string[];
}

export interface RunInfo {
  id: string;
  simulation_id: string | null;
  dds_profile_id: string | null;
  test_scenario_id: string | null;
  simulation_name: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  duration_seconds: number;
  total_events: number;
  error_count: number;
  errors?: string[];
  summary?: Record<string, any>;
  message_summary?: Record<string, any>;
  config_snapshot?: Record<string, any>;
  report?: RunReport | null;
}

export const startRun = (name: string, timeoutOverride?: number) =>
  request<{ run_id: string; status: string; simulation_name: string }>(
    `/simulations/${encodeURIComponent(name)}/run`,
    {
      method: "POST",
      body: JSON.stringify(
        timeoutOverride ? { timeout_override: timeoutOverride } : {}
      ),
    }
  );

export const listRuns = (params?: {
  simulation_name?: string;
  status?: string;
  limit?: number;
}) => {
  const qs = new URLSearchParams();
  if (params?.simulation_name) qs.set("simulation_name", params.simulation_name);
  if (params?.status) qs.set("status", params.status);
  if (params?.limit) qs.set("limit", String(params.limit));
  const q = qs.toString();
  return request<RunInfo[]>(`/runs${q ? `?${q}` : ""}`);
};

export const getRun = (id: string) => request<RunInfo>(`/runs/${id}`);

export interface RunEventInfo {
  id: number;
  timestamp: string;
  category: string;
  severity: string;
  participant: string | null;
  topic: string | null;
  endpoint: string | null;
  message_seq: number | null;
  message: string;
  detail: Record<string, any>;
}

export const getRunEvents = (
  id: string,
  params?: { category?: string; severity?: string; topic?: string; limit?: number }
) => {
  const qs = new URLSearchParams();
  if (params?.category) qs.set("category", params.category);
  if (params?.severity) qs.set("severity", params.severity);
  if (params?.topic) qs.set("topic", params.topic);
  if (params?.limit) qs.set("limit", String(params.limit));
  const q = qs.toString();
  return request<RunEventInfo[]>(`/runs/${id}/events${q ? `?${q}` : ""}`);
};

// ── Stats ───────────────────────────────────────────────────────────────────

export interface Stats {
  total_runs: number;
  passed: number;
  failed: number;
  errors: number;
  timeouts: number;
  pass_rate: number;
  total_simulations: number;
}

export const getStats = () => request<Stats>("/stats");

// ── DDS Profiles ───────────────────────────────────────────────────────────

export interface ProfileInfo {
  id: string;
  name: string;
  description: string;
  s3_key: string | null;
  has_xml: boolean;
  profile_data: Record<string, any>;
  created_at: string | null;
  updated_at: string | null;
  validation_warnings?: { severity: string; message: string; location: string }[];
}

export interface TopologyInfo {
  participants: {
    name: string;
    domain_id: number;
    domain_ref: string;
    writers: { name: string; topic: string }[];
    readers: { name: string; topic: string }[];
  }[];
  topics: { name: string; type_ref: string }[];
  domains: { name: string; domain_id: number }[];
}

export const listProfiles = () => request<ProfileInfo[]>("/profiles");

export const getProfile = (id: string) => request<ProfileInfo>(`/profiles/${id}`);

export const createProfile = (name: string, xmlContent: string, description?: string) =>
  request<ProfileInfo>("/profiles", {
    method: "POST",
    body: JSON.stringify({ name, xml_content: xmlContent, description: description || "" }),
  });

export const getProfileTopology = (id: string) =>
  request<TopologyInfo>(`/profiles/${id}/topology`);

export const fetchProfileXml = (id: string) =>
  request<{ xml: string; source: string }>(`/profiles/${id}/xml`);

export const deleteProfile = (id: string) =>
  request<{ id: string; status: string }>(`/profiles/${id}`, { method: "DELETE" });

// ── Test Scenarios ─────────────────────────────────────────────────────────

export interface ScenarioInfo {
  id: string;
  name: string;
  description: string;
  dds_profile_id: string | null;
  scenario_config: Record<string, any>;
  created_at: string | null;
  updated_at: string | null;
}

export const listScenarios = () => request<ScenarioInfo[]>("/scenarios");

export const getScenario = (id: string) => request<ScenarioInfo>(`/scenarios/${id}`);

export const createScenario = (data: {
  name: string;
  description?: string;
  dds_profile_id?: string;
  scenario_config: Record<string, any>;
}) =>
  request<ScenarioInfo>("/scenarios", {
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateScenario = (id: string, data: Record<string, any>) =>
  request<ScenarioInfo>(`/scenarios/${id}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });

export const deleteScenario = (id: string) =>
  request<{ id: string; status: string }>(`/scenarios/${id}`, { method: "DELETE" });

export const runScenario = (id: string) =>
  request<{ run_id: string; status: string; scenario_name: string }>(
    `/scenarios/${id}/run`,
    { method: "POST" }
  );

// ── Scenario Templates ──────────────────────────────────────────────────────

export interface TemplateInfo {
  name: string;
  description: string;
}

export const listTemplates = () => request<TemplateInfo[]>("/templates");

export const generateScenario = (
  profileId: string,
  template: string,
  name?: string
) =>
  request<{ scenario: Record<string, any>; template: string; profile_id: string; profile_name: string }>(
    `/profiles/${profileId}/generate-scenario`,
    {
      method: "POST",
      body: JSON.stringify({ template, name }),
    }
  );

// ── YAML Import ────────────────────────────────────────────────────────────

export const importYamlSimulation = (yamlContent: string) =>
  request<{
    scenario: { id: string; name: string; description: string; dds_profile_id: string; profile_name: string };
    profile: { id: string; name: string };
    source: string;
  }>("/simulations/from-yaml", {
    method: "POST",
    body: JSON.stringify({ yaml_content: yamlContent }),
  });

// ── WebSocket ───────────────────────────────────────────────────────────────

export interface WsInitMessage {
  type: "init";
  simulation_name: string;
  config: Record<string, any>;
  status: string;
}

export function connectRunWs(
  runId: string,
  onEvent: (data: any) => void,
  onComplete: (data: any) => void,
  onError?: (err: Event) => void,
  onInit?: (data: WsInitMessage) => void
): WebSocket {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${window.location.host}/api/runs/${runId}/live`);

  ws.onmessage = (msg) => {
    const data = JSON.parse(msg.data);
    if (data.type === "init") {
      onInit?.(data);
    } else if (data.type === "event") {
      onEvent(data.event);
    } else if (data.type === "completed") {
      onComplete(data);
    } else if (data.type === "error") {
      onError?.(new Event(data.message));
    }
  };

  ws.onerror = (err) => onError?.(err);

  return ws;
}
