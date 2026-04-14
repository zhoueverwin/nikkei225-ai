import { create } from "zustand";

export type Tab = {
  id: string;
  code: string;
  name: string;
  signal?: "positive" | "negative" | "neutral";
  type: "dashboard" | "stock" | "compare" | "earnings";
};

type AppState = {
  tabs: Tab[];
  activeTabId: string;
  sidebarCollapsed: boolean;
  addTab: (tab: Omit<Tab, "id">) => void;
  removeTab: (id: string) => void;
  setActiveTab: (id: string) => void;
  toggleSidebar: () => void;
};

const DASHBOARD_TAB: Tab = {
  id: "dashboard",
  code: "",
  name: "ダッシュボード",
  type: "dashboard",
};

export const useAppStore = create<AppState>((set) => ({
  tabs: [DASHBOARD_TAB],
  activeTabId: "dashboard",
  sidebarCollapsed: false,

  addTab: (tab) =>
    set((state) => {
      const existing = state.tabs.find(
        (t) => t.code === tab.code && t.type === tab.type
      );
      if (existing) {
        return { activeTabId: existing.id };
      }
      const newTab: Tab = { ...tab, id: `${tab.type}-${tab.code}-${Date.now()}` };
      return { tabs: [...state.tabs, newTab], activeTabId: newTab.id };
    }),

  removeTab: (id) =>
    set((state) => {
      if (id === "dashboard") return state;
      const idx = state.tabs.findIndex((t) => t.id === id);
      const newTabs = state.tabs.filter((t) => t.id !== id);
      const newActive =
        state.activeTabId === id
          ? newTabs[Math.min(idx, newTabs.length - 1)]?.id || "dashboard"
          : state.activeTabId;
      return { tabs: newTabs, activeTabId: newActive };
    }),

  setActiveTab: (id) => set({ activeTabId: id }),
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
}));
