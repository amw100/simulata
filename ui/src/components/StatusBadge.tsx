import {
  CheckCircle2,
  XCircle,
  Clock,
  AlertTriangle,
  Loader2,
} from "lucide-react";

const STATUS_STYLES: Record<string, { bg: string; text: string; icon: any }> = {
  passed: { bg: "bg-emerald-900/40 border border-emerald-700/30", text: "text-emerald-400", icon: CheckCircle2 },
  failed: { bg: "bg-red-900/40 border border-red-700/30", text: "text-red-400", icon: XCircle },
  error: { bg: "bg-red-900/40 border border-red-700/30", text: "text-red-400", icon: AlertTriangle },
  timeout: { bg: "bg-amber-900/40 border border-amber-700/30", text: "text-amber-400", icon: Clock },
  running: { bg: "bg-navy-900/40 border border-navy-600/30", text: "text-navy-300", icon: Loader2 },
  pending: { bg: "bg-midnight-800 border border-midnight-600/30", text: "text-midnight-300", icon: Clock },
};

export default function StatusBadge({
  status,
  size = "sm",
}: {
  status: string;
  size?: "sm" | "lg";
}) {
  const style = STATUS_STYLES[status] ?? STATUS_STYLES.pending;
  const Icon = style.icon;
  const isRunning = status === "running";
  const textSize = size === "lg" ? "text-lg font-semibold" : "text-xs font-medium";
  const iconSize = size === "lg" ? 20 : 14;
  const px = size === "lg" ? "px-3 py-1.5" : "px-2 py-0.5";

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full ${style.bg} ${style.text} ${textSize} ${px}`}
    >
      <Icon size={iconSize} className={isRunning ? "animate-spin" : ""} />
      {status.toUpperCase()}
    </span>
  );
}
