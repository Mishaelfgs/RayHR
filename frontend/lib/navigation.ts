import {
  BarChart3,
  Bot,
  CalendarDays,
  FileText,
  GraduationCap,
  LayoutDashboard,
  LineChart,
  Settings,
  Target,
  UserPlus,
  Users,
  Workflow,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  title: string;
  href: string;
  icon: LucideIcon;
  /** Key in /system/capabilities used to label modules that are not live yet. */
  capability?: string;
  description: string;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const NAV: NavGroup[] = [
  {
    label: "Overview",
    items: [
      {
        title: "Command Centre",
        href: "/command-centre",
        icon: LayoutDashboard,
        capability: "command_centre",
        description: "Unified view of people operations, approvals and activity.",
      },
    ],
  },
  {
    label: "Workforce",
    items: [
      { title: "People", href: "/people", icon: Users, capability: "people", description: "Employee directory, profiles and organisation structure." },
      { title: "Recruitment", href: "/recruitment", icon: UserPlus, capability: "recruitment", description: "Requisitions, vacancies, candidates and hiring pipeline." },
      { title: "Leave & Attendance", href: "/leave", icon: CalendarDays, capability: "leave", description: "Leave types, balances, requests, holidays and attendance." },
      { title: "Performance", href: "/performance", icon: Target, capability: "performance", description: "Cycles, goals, KPIs, assessments and feedback." },
      { title: "Learning", href: "/learning", icon: GraduationCap, capability: "learning", description: "Programmes, courses, learning paths and certifications." },
      { title: "Documents", href: "/documents", icon: FileText, capability: "documents", description: "Secure HR documents, the policy library, templates and generation." },
    ],
  },
  {
    label: "Intelligence",
    items: [
      { title: "Automation Studio", href: "/automation", icon: Workflow, capability: "automation", description: "Configure, run and monitor HR workflows." },
      { title: "AI Agents", href: "/agents", icon: Bot, capability: "agents", description: "Orchestrator and specialist agents, autonomy and run history." },
      { title: "Workforce Intelligence", href: "/intelligence", icon: LineChart, capability: "intelligence", description: "Turnover, hiring, leave, performance and training analytics with evidence." },
      { title: "Reports", href: "/reports", icon: BarChart3, capability: "reports", description: "Standard HR reports as CSV or Excel, on demand or on a schedule." },
    ],
  },
  {
    label: "Administration",
    items: [
      { title: "Settings", href: "/settings", icon: Settings, description: "Organisation, account, roles and access." },
    ],
  },
];

export const ALL_NAV_ITEMS = NAV.flatMap((g) => g.items);

export function findNavItem(pathname: string): NavItem | undefined {
  return ALL_NAV_ITEMS.find((i) => pathname === i.href || pathname.startsWith(`${i.href}/`));
}
