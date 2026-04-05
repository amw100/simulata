interface TopicStat {
  sent: number;
  received: number;
  lost: number;
  rejected?: number;
  loss_percent: number;
}

export default function TopicStats({
  stats,
}: {
  stats: Record<string, TopicStat>;
}) {
  const entries = Object.entries(stats);
  if (entries.length === 0) return null;

  return (
    <div className="rounded-lg border border-midnight-700/50 overflow-hidden">
      <table className="w-full text-sm">
        <thead>
          <tr className="bg-midnight-900/60 text-midnight-300 text-xs uppercase tracking-wider">
            <th className="text-left px-4 py-2">Topic</th>
            <th className="text-right px-4 py-2">Sent</th>
            <th className="text-right px-4 py-2">Received</th>
            <th className="text-right px-4 py-2">Lost</th>
            <th className="text-right px-4 py-2">Loss %</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-800/50">
          {entries.map(([topic, s]) => (
            <tr key={topic} className="hover:bg-midnight-900/30">
              <td className="px-4 py-2 font-mono text-navy-300">{topic}</td>
              <td className="px-4 py-2 text-right tabular-nums">{s.sent}</td>
              <td className="px-4 py-2 text-right tabular-nums">{s.received}</td>
              <td className="px-4 py-2 text-right tabular-nums">
                <span className={s.lost > 0 ? "text-red-400" : "text-midnight-500"}>
                  {s.lost}
                </span>
              </td>
              <td className="px-4 py-2 text-right tabular-nums">
                <span
                  className={
                    s.loss_percent > 0
                      ? "text-red-400 font-semibold"
                      : "text-emerald-400"
                  }
                >
                  {s.loss_percent.toFixed(1)}%
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
