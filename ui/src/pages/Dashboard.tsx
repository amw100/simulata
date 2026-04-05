import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  FlaskConical,
  Play,
  CheckCircle2,
  Percent,
  Activity,
} from "lucide-react";
import {
  getStats,
  listRuns,
  listScenarios,
  runScenario,
  type RunInfo,
  type ScenarioInfo,
  type Stats,
} from "../api";
import RunCard from "../components/RunCard";
import { useToast } from "../components/Toast";

const CARD_STYLES: Record<
  string,
  { iconBg: string; iconColor: string; ring: string }
> = {
  cyan: {
    iconBg: "bg-cyan-500/10",
    iconColor: "text-cyan-400",
    ring: "ring-1 ring-cyan-500/20",
  },
  blue: {
    iconBg: "bg-blue-500/10",
    iconColor: "text-blue-400",
    ring: "ring-1 ring-blue-500/20",
  },
  emerald: {
    iconBg: "bg-emerald-500/10",
    iconColor: "text-emerald-400",
    ring: "ring-1 ring-emerald-500/20",
  },
  amber: {
    iconBg: "bg-amber-500/10",
    iconColor: "text-amber-400",
    ring: "ring-1 ring-amber-500/20",
  },
  red: {
    iconBg: "bg-red-500/10",
    iconColor: "text-red-400",
    ring: "ring-1 ring-red-500/20",
  },
};

function StatCard({
  label,
  value,
  icon: Icon,
  accent,
}: {
  label: string;
  value: string | number;
  icon: any;
  accent: string;
}) {
  const style = CARD_STYLES[accent] ?? CARD_STYLES.cyan;
  return (
    <div className="bg-gray-900/50 rounded-xl border border-gray-800/60 p-5 flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <div className={`p-2 rounded-lg ${style.iconBg} ${style.ring}`}>
          <Icon size={18} className={style.iconColor} />
        </div>
        <span className="text-[11px] uppercase tracking-widest text-gray-500 font-medium">
          {label}
        </span>
      </div>
      <div className="text-3xl font-bold tabular-nums tracking-tight">
        {value}
      </div>
    </div>
  );
}

export default function Dashboard() {
  const navigate = useNavigate();
  const { toast } = useToast();
  const [stats, setStats] = useState<Stats | null>(null);
  const [recentRuns, setRecentRuns] = useState<RunInfo[]>([]);
  const [simulations, setSimulations] = useState<ScenarioInfo[]>([]);
  const [loading, setLoading] = useState(true);

  const refresh = async () => {
    try {
      const [s, r, sims] = await Promise.all([
        getStats(),
        listRuns({ limit: 10 }),
        listScenarios(),
      ]);
      setStats(s);
      setRecentRuns(r);
      setSimulations(sims);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refresh();
  }, []);

  const handleRun = async (id: string, name: string) => {
    try {
      const result = await runScenario(id);
      toast("Simulation started", "info");
      navigate(`/run/${result.run_id}`, { state: { simName: name } });
    } catch (err: any) {
      toast(err.message, "error");
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full text-gray-500">
        Loading...
      </div>
    );
  }

  const passRateAccent =
    stats && stats.pass_rate >= 90
      ? "emerald"
      : stats && stats.pass_rate >= 50
        ? "amber"
        : "red";

  return (
    <div className="p-8 max-w-6xl mx-auto space-y-8">
      <div>
        <h1 className="text-2xl font-bold">Dashboard</h1>
        <p className="text-sm text-gray-500 mt-1">
          Overview of your DDS simulation testing
        </p>
      </div>

      {/* Stats grid */}
      {stats && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <StatCard
            label="Simulations"
            value={simulations.length}
            icon={FlaskConical}
            accent="cyan"
          />
          <StatCard
            label="Total Runs"
            value={stats.total_runs}
            icon={Activity}
            accent="blue"
          />
          <StatCard
            label="Passed"
            value={stats.passed}
            icon={CheckCircle2}
            accent="emerald"
          />
          <StatCard
            label="Pass Rate"
            value={`${stats.pass_rate}%`}
            icon={Percent}
            accent={passRateAccent}
          />
        </div>
      )}

      {/* Quick run */}
      {simulations.filter((s) => s.dds_profile_id).length > 0 && (
        <div>
          <h2 className="text-lg font-semibold mb-3">Quick Run</h2>
          <div className="flex flex-wrap gap-2">
            {simulations
              .filter((s) => s.dds_profile_id)
              .map((sim) => (
                <button
                  key={sim.id}
                  onClick={() => handleRun(sim.id, sim.name)}
                  className="group flex items-center gap-2 px-4 py-2.5 rounded-lg bg-gray-900/50 border border-gray-800/60 text-gray-300 hover:border-cyan-800/50 hover:bg-cyan-950/30 hover:text-cyan-400 transition-all text-sm"
                >
                  <Play
                    size={14}
                    className="text-gray-500 group-hover:text-cyan-400 transition-colors"
                  />
                  {sim.name}
                </button>
              ))}
          </div>
        </div>
      )}

      {/* Recent runs */}
      <div>
        <h2 className="text-lg font-semibold mb-3">Recent Runs</h2>
        {recentRuns.length === 0 ? (
          <p className="text-gray-500 text-sm">
            No runs yet. Create a simulation and run it.
          </p>
        ) : (
          <div className="space-y-2">
            {recentRuns.map((run) => (
              <RunCard key={run.id} run={run} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
