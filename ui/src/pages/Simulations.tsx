import { useEffect, useState, useCallback, useRef } from "react";
import { useNavigate } from "react-router-dom";
import {
  Plus,
  Trash2,
  Play,
  ChevronDown,
  ChevronRight,
  ClipboardList,
  Upload,
} from "lucide-react";
import {
  listScenarios,
  listProfiles,
  listTemplates,
  generateScenario,
  createScenario,
  deleteScenario,
  runScenario,
  importYamlSimulation,
  type ScenarioInfo,
  type ProfileInfo,
  type TemplateInfo,
} from "../api";
import { useToast } from "../components/Toast";

const ACTION_TYPES = [
  { value: "start_participant", label: "Start Participant" },
  { value: "stop_participant", label: "Stop Participant" },
  { value: "send_messages", label: "Send Messages" },
  { value: "wait", label: "Wait" },
];

const ASSERTION_TYPES = [
  { value: "delivery_complete", label: "Delivery Complete" },
  { value: "all_matched", label: "All Matched" },
  { value: "no_incompatible_qos", label: "No Incompatible QoS" },
  { value: "no_errors", label: "No Errors" },
  { value: "ordered_delivery", label: "Ordered Delivery" },
  { value: "discovery_complete", label: "Discovery Complete" },
  { value: "max_loss_percent", label: "Max Loss %" },
  { value: "domain_isolated", label: "Domain Isolated" },
];

interface ActionDraft {
  type: string;
  participant_ref: string;
  params: Record<string, any>;
}

interface PhaseDraft {
  name: string;
  phase_type: string;
  actions: ActionDraft[];
  expanded: boolean;
}

interface AssertionDraft {
  type: string;
  scope: string;
  params: Record<string, any>;
}

export default function Simulations() {
  const navigate = useNavigate();
  const { toast } = useToast();
  const [scenarios, setScenarios] = useState<ScenarioInfo[]>([]);
  const [profiles, setProfiles] = useState<ProfileInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Create form
  const [showCreate, setShowCreate] = useState(false);
  const [scenarioName, setScenarioName] = useState("");
  const [scenarioDesc, setScenarioDesc] = useState("");
  const [selectedProfileId, setSelectedProfileId] = useState("");
  const [phases, setPhases] = useState<PhaseDraft[]>([
    { name: "setup", phase_type: "setup", actions: [], expanded: true },
    { name: "test", phase_type: "test", actions: [], expanded: true },
  ]);
  const [assertions, setAssertions] = useState<AssertionDraft[]>([
    { type: "delivery_complete", scope: "all", params: {} },
    { type: "no_errors", scope: "all", params: {} },
  ]);
  const [creating, setCreating] = useState(false);

  // Template generation
  const [templates, setTemplates] = useState<TemplateInfo[]>([]);
  const [selectedTemplate, setSelectedTemplate] = useState("");
  const [generating, setGenerating] = useState(false);

  // YAML import
  const yamlInputRef = useRef<HTMLInputElement>(null);
  const [importing, setImporting] = useState(false);

  // Transport settings
  const [transportLatencyMs, setTransportLatencyMs] = useState(0);
  const [transportJitterMs, setTransportJitterMs] = useState(0);

  // Participant names from selected profile
  const [participantNames, setParticipantNames] = useState<string[]>([]);

  const load = useCallback(async () => {
    try {
      setLoading(true);
      const [s, p, t] = await Promise.all([listScenarios(), listProfiles(), listTemplates()]);
      setScenarios(s);
      setProfiles(p);
      setTemplates(t);
      setError(null);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // Extract participant names from selected profile
  useEffect(() => {
    if (!selectedProfileId) {
      setParticipantNames([]);
      return;
    }
    const profile = profiles.find((p) => p.id === selectedProfileId);
    if (profile?.profile_data) {
      const names: string[] = [];
      for (const lib of profile.profile_data.participant_libraries || []) {
        for (const p of lib.participants || []) {
          names.push(p.name);
        }
      }
      setParticipantNames(names);
    }
  }, [selectedProfileId, profiles]);

  const addAction = (phaseIdx: number) => {
    const updated = [...phases];
    updated[phaseIdx].actions.push({
      type: "start_participant",
      participant_ref: participantNames[0] || "",
      params: {},
    });
    setPhases(updated);
  };

  const removeAction = (phaseIdx: number, actionIdx: number) => {
    const updated = [...phases];
    updated[phaseIdx].actions.splice(actionIdx, 1);
    setPhases(updated);
  };

  const updateAction = (
    phaseIdx: number,
    actionIdx: number,
    field: string,
    value: any
  ) => {
    const updated = [...phases];
    (updated[phaseIdx].actions[actionIdx] as any)[field] = value;
    setPhases(updated);
  };

  const addPhase = () => {
    setPhases([
      ...phases,
      {
        name: `phase_${phases.length + 1}`,
        phase_type: "custom",
        actions: [],
        expanded: true,
      },
    ]);
  };

  const removePhase = (idx: number) => {
    setPhases(phases.filter((_, i) => i !== idx));
  };

  const toggleAssertion = (type: string) => {
    const existing = assertions.findIndex((a) => a.type === type);
    if (existing >= 0) {
      setAssertions(assertions.filter((_, i) => i !== existing));
    } else {
      setAssertions([...assertions, { type, scope: "all", params: {} }]);
    }
  };

  const handleCreate = async () => {
    if (!scenarioName.trim()) return;
    setCreating(true);
    try {
      const scenarioConfig = {
        name: scenarioName,
        description: scenarioDesc,
        dds_profile_id: selectedProfileId || null,
        timeout_seconds: 30,
        transport_latency_ms: transportLatencyMs,
        transport_jitter_ms: transportJitterMs,
        phases: phases.map((p) => ({
          name: p.name,
          phase_type: p.phase_type,
          actions: p.actions.map((a) => ({
            type: a.type,
            participant_ref: a.participant_ref || null,
            params: a.params,
          })),
        })),
        assertions: assertions.map((a) => ({
          type: a.type,
          scope: a.scope,
          params: a.params,
        })),
        deploy_targets: [],
      };

      await createScenario({
        name: scenarioName,
        description: scenarioDesc,
        dds_profile_id: selectedProfileId || undefined,
        scenario_config: scenarioConfig,
      });

      setShowCreate(false);
      setScenarioName("");
      setScenarioDesc("");
      toast("Simulation created successfully", "success");
      await load();
    } catch (e: any) {
      toast(e.message, "error");
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await deleteScenario(id);
      toast("Simulation deleted", "success");
      await load();
    } catch (e: any) {
      toast(e.message, "error");
    }
  };

  const handleRun = async (id: string) => {
    try {
      const result = await runScenario(id);
      toast("Simulation started", "info");
      navigate(`/run/${result.run_id}`);
    } catch (e: any) {
      toast(e.message, "error");
    }
  };

  const handleGenerate = async () => {
    if (!selectedProfileId || !selectedTemplate) return;
    setGenerating(true);
    try {
      const result = await generateScenario(
        selectedProfileId,
        selectedTemplate,
        scenarioName || undefined
      );
      const sc = result.scenario;

      if (sc.name && !scenarioName) setScenarioName(sc.name);
      if (sc.description) setScenarioDesc(sc.description);
      if (sc.transport_latency_ms != null) setTransportLatencyMs(sc.transport_latency_ms);
      if (sc.transport_jitter_ms != null) setTransportJitterMs(sc.transport_jitter_ms);

      const newPhases: PhaseDraft[] = (sc.phases || []).map((p: any) => ({
        name: p.name,
        phase_type: p.phase_type || "custom",
        actions: (p.actions || []).map((a: any) => ({
          type: a.type,
          participant_ref: a.participant_ref || "",
          params: a.params || {},
        })),
        expanded: true,
      }));
      setPhases(newPhases.length > 0 ? newPhases : phases);

      const newAssertions: AssertionDraft[] = (sc.assertions || []).map((a: any) => ({
        type: a.type,
        scope: a.scope || "all",
        params: a.params || {},
      }));
      setAssertions(newAssertions.length > 0 ? newAssertions : assertions);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setGenerating(false);
    }
  };

  const handleYamlImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setImporting(true);
    setError(null);
    try {
      const yamlContent = await file.text();
      await importYamlSimulation(yamlContent);
      toast(`Imported "${file.name}" as a simulation`, "success");
      await load();
    } catch (err: any) {
      toast(`YAML import failed: ${err.message}`, "error");
    } finally {
      setImporting(false);
      if (yamlInputRef.current) yamlInputRef.current.value = "";
    }
  };

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">Simulations</h1>
          <p className="text-sm text-gray-400 mt-1">
            Define, configure, and run DDS deployment simulations
          </p>
        </div>
        <div className="flex items-center gap-2">
          <input
            ref={yamlInputRef}
            type="file"
            accept=".yaml,.yml"
            onChange={handleYamlImport}
            className="hidden"
          />
          <button
            onClick={() => yamlInputRef.current?.click()}
            disabled={importing}
            className="flex items-center gap-2 px-4 py-2 bg-gray-700 hover:bg-gray-600 rounded-lg text-sm font-medium transition-colors"
          >
            <Upload size={16} />
            {importing ? "Importing..." : "Import YAML"}
          </button>
          <button
            onClick={() => setShowCreate(!showCreate)}
            className="flex items-center gap-2 px-4 py-2 bg-cyan-600 hover:bg-cyan-700 rounded-lg text-sm font-medium transition-colors"
          >
            <Plus size={16} />
            New Simulation
          </button>
        </div>
      </div>

      {error && (
        <div className="bg-red-900/30 border border-red-800 rounded-lg p-3 text-sm text-red-300">
          {error}
          <button
            onClick={() => setError(null)}
            className="ml-2 text-red-400 hover:text-red-300"
          >
            dismiss
          </button>
        </div>
      )}

      {/* Create Form */}
      {showCreate && (
        <div className="bg-gray-800/50 border border-gray-700 rounded-lg p-4 space-y-4">
          <h3 className="text-sm font-semibold text-gray-300">
            New Simulation
          </h3>

          {/* Basic Info */}
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs text-gray-400 mb-1">Name</label>
              <input
                value={scenarioName}
                onChange={(e) => setScenarioName(e.target.value)}
                className="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-sm"
                placeholder="e.g. sensor_basic_test"
              />
            </div>
            <div>
              <label className="block text-xs text-gray-400 mb-1">
                DDS Profile
              </label>
              <select
                value={selectedProfileId}
                onChange={(e) => setSelectedProfileId(e.target.value)}
                className="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-sm"
              >
                <option value="">Select a profile...</option>
                {profiles.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <label className="block text-xs text-gray-400 mb-1">
              Description
            </label>
            <input
              value={scenarioDesc}
              onChange={(e) => setScenarioDesc(e.target.value)}
              className="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-sm"
              placeholder="Optional description"
            />
          </div>

          {/* Transport Settings */}
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs text-gray-400 mb-1">
                Transport Latency (ms)
              </label>
              <input
                type="number"
                min="0"
                step="1"
                value={transportLatencyMs}
                onChange={(e) =>
                  setTransportLatencyMs(parseFloat(e.target.value) || 0)
                }
                className="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-sm"
                placeholder="0 = instant delivery"
              />
              <p className="text-xs text-gray-500 mt-0.5">
                Simulated network latency for message delivery
              </p>
            </div>
            <div>
              <label className="block text-xs text-gray-400 mb-1">
                Latency Jitter (ms)
              </label>
              <input
                type="number"
                min="0"
                step="1"
                value={transportJitterMs}
                onChange={(e) =>
                  setTransportJitterMs(parseFloat(e.target.value) || 0)
                }
                className="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-sm"
                placeholder="0 = no jitter"
              />
              <p className="text-xs text-gray-500 mt-0.5">
                Random jitter added to latency (0 to this value)
              </p>
            </div>
          </div>

          {/* Generate from Template */}
          {selectedProfileId && templates.length > 0 && (
            <div className="bg-gray-900/50 border border-gray-700 rounded-lg p-3">
              <h4 className="text-xs font-semibold text-gray-400 mb-2 uppercase tracking-wider">
                Generate from Template
              </h4>
              <div className="flex items-center gap-3">
                <select
                  value={selectedTemplate}
                  onChange={(e) => setSelectedTemplate(e.target.value)}
                  className="flex-1 bg-gray-900 border border-gray-700 rounded px-3 py-2 text-sm"
                >
                  <option value="">Select a template...</option>
                  {templates.map((t) => (
                    <option key={t.name} value={t.name}>
                      {t.name.replace(/_/g, " ")} — {t.description}
                    </option>
                  ))}
                </select>
                <button
                  onClick={handleGenerate}
                  disabled={!selectedTemplate || generating}
                  className="px-4 py-2 bg-purple-700 hover:bg-purple-600 disabled:opacity-40 rounded text-sm font-medium transition-colors whitespace-nowrap"
                >
                  {generating ? "Generating..." : "Generate"}
                </button>
              </div>
              <p className="text-xs text-gray-500 mt-1.5">
                Auto-populates phases, actions, and assertions from the selected profile's topology.
              </p>
            </div>
          )}

          {/* Phases */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <h4 className="text-sm font-semibold text-gray-300">Phases</h4>
              <button
                onClick={addPhase}
                className="text-xs text-cyan-400 hover:text-cyan-300"
              >
                + Add Phase
              </button>
            </div>
            <div className="space-y-2">
              {phases.map((phase, pi) => (
                <div
                  key={pi}
                  className="bg-gray-900 border border-gray-700 rounded-lg p-3"
                >
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => {
                          const u = [...phases];
                          u[pi].expanded = !u[pi].expanded;
                          setPhases(u);
                        }}
                      >
                        {phase.expanded ? (
                          <ChevronDown size={14} className="text-gray-400" />
                        ) : (
                          <ChevronRight size={14} className="text-gray-400" />
                        )}
                      </button>
                      <input
                        value={phase.name}
                        onChange={(e) => {
                          const u = [...phases];
                          u[pi].name = e.target.value;
                          setPhases(u);
                        }}
                        className="bg-transparent border-b border-gray-700 text-sm font-medium px-1 py-0.5 w-32"
                      />
                      <span className="text-xs text-gray-500">
                        ({phase.actions.length} actions)
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => addAction(pi)}
                        className="text-xs text-cyan-400 hover:text-cyan-300"
                      >
                        + Action
                      </button>
                      {phases.length > 1 && (
                        <button
                          onClick={() => removePhase(pi)}
                          className="text-xs text-red-400 hover:text-red-300"
                        >
                          Remove
                        </button>
                      )}
                    </div>
                  </div>

                  {phase.expanded && phase.actions.length > 0 && (
                    <div className="mt-2 space-y-2">
                      {phase.actions.map((action, ai) => (
                        <div
                          key={ai}
                          className="flex items-center gap-2 bg-gray-800 rounded p-2"
                        >
                          <select
                            value={action.type}
                            onChange={(e) =>
                              updateAction(pi, ai, "type", e.target.value)
                            }
                            className="bg-gray-900 border border-gray-700 rounded px-2 py-1 text-xs"
                          >
                            {ACTION_TYPES.map((t) => (
                              <option key={t.value} value={t.value}>
                                {t.label}
                              </option>
                            ))}
                          </select>

                          {(action.type === "start_participant" ||
                            action.type === "stop_participant" ||
                            action.type === "send_messages") && (
                            <select
                              value={action.participant_ref}
                              onChange={(e) =>
                                updateAction(
                                  pi,
                                  ai,
                                  "participant_ref",
                                  e.target.value
                                )
                              }
                              className="bg-gray-900 border border-gray-700 rounded px-2 py-1 text-xs"
                            >
                              <option value="">Participant...</option>
                              {participantNames.map((n) => (
                                <option key={n} value={n}>
                                  {n}
                                </option>
                              ))}
                            </select>
                          )}

                          {action.type === "send_messages" && (
                            <>
                              <input
                                type="number"
                                placeholder="count"
                                value={action.params.count || ""}
                                onChange={(e) =>
                                  updateAction(pi, ai, "params", {
                                    ...action.params,
                                    count: parseInt(e.target.value) || 10,
                                  })
                                }
                                className="bg-gray-900 border border-gray-700 rounded px-2 py-1 text-xs w-20"
                              />
                              <span className="text-xs text-gray-500">msgs</span>
                            </>
                          )}

                          {action.type === "wait" && (
                            <>
                              <input
                                type="number"
                                step="0.1"
                                placeholder="seconds"
                                value={action.params.seconds || ""}
                                onChange={(e) =>
                                  updateAction(pi, ai, "params", {
                                    seconds: parseFloat(e.target.value) || 1,
                                  })
                                }
                                className="bg-gray-900 border border-gray-700 rounded px-2 py-1 text-xs w-20"
                              />
                              <span className="text-xs text-gray-500">sec</span>
                            </>
                          )}

                          <button
                            onClick={() => removeAction(pi, ai)}
                            className="ml-auto text-gray-500 hover:text-red-400"
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>

          {/* Assertions */}
          <div>
            <h4 className="text-sm font-semibold text-gray-300 mb-2">
              Assertions
            </h4>
            <div className="grid grid-cols-2 gap-2">
              {ASSERTION_TYPES.map((at) => {
                const active = assertions.some((a) => a.type === at.value);
                return (
                  <button
                    key={at.value}
                    onClick={() => toggleAssertion(at.value)}
                    className={`flex items-center gap-2 px-3 py-2 rounded text-xs text-left transition-colors ${
                      active
                        ? "bg-cyan-900/30 text-cyan-300 border border-cyan-800"
                        : "bg-gray-900 text-gray-400 border border-gray-700 hover:border-gray-600"
                    }`}
                  >
                    <ClipboardList size={12} />
                    {at.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Submit */}
          <div className="flex justify-end gap-2">
            <button
              onClick={() => setShowCreate(false)}
              className="px-3 py-1.5 text-sm text-gray-400 hover:text-gray-200"
            >
              Cancel
            </button>
            <button
              onClick={handleCreate}
              disabled={creating || !scenarioName}
              className="px-4 py-1.5 bg-cyan-600 hover:bg-cyan-700 disabled:opacity-50 rounded text-sm font-medium transition-colors"
            >
              {creating ? "Creating..." : "Create Simulation"}
            </button>
          </div>
        </div>
      )}

      {/* Simulation List */}
      {loading ? (
        <div className="text-center text-gray-500 py-12">
          Loading simulations...
        </div>
      ) : scenarios.length === 0 ? (
        <div className="text-center text-gray-500 py-12">
          No simulations yet. Create one or import a YAML config.
        </div>
      ) : (
        <div className="space-y-3">
          {scenarios.map((s) => {
            const config = s.scenario_config || {};
            const phaseCount = config.phases?.length || 0;
            const assertionCount = config.assertions?.length || 0;
            const profileMatch = profiles.find(
              (p) => p.id === s.dds_profile_id
            );

            return (
              <div
                key={s.id}
                className="bg-gray-800/50 border border-gray-700 rounded-lg p-4"
              >
                <div className="flex items-center justify-between">
                  <div>
                    <h3 className="font-semibold">{s.name}</h3>
                    <p className="text-xs text-gray-400 mt-0.5">
                      {s.description || "No description"} &middot;{" "}
                      {profileMatch
                        ? `Profile: ${profileMatch.name}`
                        : "No profile linked"}
                    </p>
                    <div className="flex gap-3 mt-1 text-xs text-gray-500">
                      <span>{phaseCount} phases</span>
                      <span>{assertionCount} assertions</span>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => handleRun(s.id)}
                      disabled={!s.dds_profile_id}
                      className="flex items-center gap-1 px-3 py-1.5 bg-green-700 hover:bg-green-600 disabled:opacity-40 rounded text-xs font-medium transition-colors"
                      title={
                        s.dds_profile_id
                          ? "Run simulation"
                          : "Link a profile first"
                      }
                    >
                      <Play size={12} />
                      Run
                    </button>
                    <button
                      onClick={() => handleDelete(s.id)}
                      className="p-2 text-gray-400 hover:text-red-400 hover:bg-gray-700 rounded"
                    >
                      <Trash2 size={16} />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
