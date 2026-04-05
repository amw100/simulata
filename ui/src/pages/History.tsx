import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Filter, ArrowUpDown } from "lucide-react";
import { listRuns, listScenarios, type RunInfo, type ScenarioInfo } from "../api";
import StatusBadge from "../components/StatusBadge";

type SortKey = "simulation_name" | "status" | "duration_seconds" | "total_events" | "error_count" | "started_at";
type SortDir = "asc" | "desc";

export default function History() {
  const navigate = useNavigate();
  const [runs, setRuns] = useState<RunInfo[]>([]);
  const [scenarios, setScenarios] = useState<ScenarioInfo[]>([]);
  const [filterSim, setFilterSim] = useState("");
  const [filterStatus, setFilterStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [sortKey, setSortKey] = useState<SortKey>("started_at");
  const [sortDir, setSortDir] = useState<SortDir>("desc");

  const refresh = async () => {
    setLoading(true);
    try {
      const [r, s] = await Promise.all([
        listRuns({
          simulation_name: filterSim || undefined,
          status: filterStatus || undefined,
          limit: 100,
        }),
        listScenarios(),
      ]);
      setRuns(r);
      setScenarios(s);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refresh();
  }, [filterSim, filterStatus]);

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir(sortDir === "asc" ? "desc" : "asc");
    } else {
      setSortKey(key);
      setSortDir(key === "started_at" ? "desc" : "asc");
    }
  };

  const sortedRuns = [...runs].sort((a, b) => {
    const dir = sortDir === "asc" ? 1 : -1;
    const av = a[sortKey];
    const bv = b[sortKey];
    if (av == null && bv == null) return 0;
    if (av == null) return dir;
    if (bv == null) return -dir;
    if (typeof av === "string" && typeof bv === "string") return av.localeCompare(bv) * dir;
    return ((av as number) - (bv as number)) * dir;
  });

  const SortHeader = ({ label, field }: { label: string; field: SortKey }) => (
    <th
      className="px-4 py-3 cursor-pointer hover:text-gray-200 transition-colors select-none"
      onClick={() => toggleSort(field)}
    >
      <span className="flex items-center gap-1">
        {label}
        {sortKey === field && (
          <ArrowUpDown size={12} className="text-cyan-400" />
        )}
      </span>
    </th>
  );

  return (
    <div className="p-8 max-w-6xl mx-auto space-y-6">
      <h1 className="text-2xl font-bold">Run History</h1>

      {/* Filters */}
      <div className="flex gap-3 items-center">
        <Filter size={16} className="text-gray-500" />
        <select
          value={filterSim}
          onChange={(e) => setFilterSim(e.target.value)}
          className="bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-sm text-gray-300"
        >
          <option value="">All simulations</option>
          {scenarios.map((s) => (
            <option key={s.id} value={s.name}>
              {s.name}
            </option>
          ))}
        </select>
        <select
          value={filterStatus}
          onChange={(e) => setFilterStatus(e.target.value)}
          className="bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-sm text-gray-300"
        >
          <option value="">All statuses</option>
          <option value="passed">Passed</option>
          <option value="failed">Failed</option>
          <option value="error">Error</option>
          <option value="timeout">Timeout</option>
        </select>
        <span className="text-sm text-gray-500 ml-auto">
          {runs.length} runs
        </span>
      </div>

      {/* Table */}
      {loading ? (
        <div className="text-center py-16 text-gray-500">Loading...</div>
      ) : runs.length === 0 ? (
        <div className="text-center py-16 text-gray-500">
          <p>No runs match the filters.</p>
        </div>
      ) : (
        <div className="rounded-lg border border-gray-800 overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="bg-gray-900/50 text-gray-400 text-xs uppercase tracking-wider text-left">
                <SortHeader label="Simulation" field="simulation_name" />
                <SortHeader label="Status" field="status" />
                <SortHeader label="Duration" field="duration_seconds" />
                <SortHeader label="Events" field="total_events" />
                <SortHeader label="Errors" field="error_count" />
                <SortHeader label="Started" field="started_at" />
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-800/50">
              {sortedRuns.map((run) => (
                <tr
                  key={run.id}
                  onClick={() => navigate(`/run/${run.id}`)}
                  className="hover:bg-gray-900/40 cursor-pointer transition-colors"
                >
                  <td className="px-4 py-3 font-medium">
                    {run.simulation_name}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={run.status} />
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums text-gray-300">
                    {(run.duration_seconds ?? 0).toFixed(3)}s
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums text-gray-400">
                    {run.total_events}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums">
                    <span
                      className={
                        run.error_count > 0 ? "text-red-400" : "text-gray-600"
                      }
                    >
                      {run.error_count}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-gray-500">
                    {run.started_at
                      ? new Date(run.started_at).toLocaleString()
                      : "\u2014"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
