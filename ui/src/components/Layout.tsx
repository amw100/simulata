import { NavLink } from "react-router-dom";
import {
  LayoutDashboard,
  FlaskConical,
  History,
  Radio,
  FileCode2,
} from "lucide-react";
import type { ReactNode } from "react";

const NAV_SECTIONS = [
  {
    label: "TESTING",
    items: [
      { to: "/profiles", label: "DDS Profiles", icon: FileCode2 },
      { to: "/simulations", label: "Simulations", icon: FlaskConical },
    ],
  },
  {
    label: "MONITORING",
    items: [
      { to: "/", label: "Dashboard", icon: LayoutDashboard },
      { to: "/history", label: "History", icon: History },
    ],
  },
];

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-screen">
      {/* Sidebar */}
      <aside className="w-56 shrink-0 bg-gray-900 border-r border-gray-800 flex flex-col">
        <div className="flex items-center gap-2 px-5 py-4 border-b border-gray-800">
          <Radio size={22} className="text-cyan-400" />
          <span className="text-lg font-bold tracking-tight">Simulata</span>
        </div>
        <nav className="flex-1 px-3 py-4 space-y-5">
          {NAV_SECTIONS.map((section) => (
            <div key={section.label}>
              <div className="px-3 mb-2 text-[10px] font-semibold uppercase tracking-widest text-gray-600">
                {section.label}
              </div>
              <div className="space-y-1">
                {section.items.map(({ to, label, icon: Icon }) => (
                  <NavLink
                    key={to}
                    to={to}
                    end={to === "/"}
                    className={({ isActive }) =>
                      `flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors ${
                        isActive
                          ? "bg-cyan-950/50 text-cyan-400 border-l-2 border-cyan-400"
                          : "text-gray-400 hover:text-gray-200 hover:bg-gray-800/50 border-l-2 border-transparent"
                      }`
                    }
                  >
                    <Icon size={18} />
                    {label}
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>
        <div className="px-5 py-3 border-t border-gray-800 text-xs text-gray-600">
          Simulata v0.1.0
        </div>
      </aside>

      {/* Main content */}
      <main className="flex-1 overflow-y-auto">{children}</main>
    </div>
  );
}
