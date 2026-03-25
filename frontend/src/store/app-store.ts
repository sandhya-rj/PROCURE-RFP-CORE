'use client';
/**
 * Global Zustand store for RFP platform state.
 */

import { create } from 'zustand';
import type { RFPOpportunity, SearchFilters, PlatformStats } from '../types';

interface AppStore {
  // Search state
  searchFilters: SearchFilters;
  setSearchFilters: (filters: Partial<SearchFilters>) => void;
  resetSearchFilters: () => void;

  // Selected opportunity for detail view
  selectedOpportunity: RFPOpportunity | null;
  setSelectedOpportunity: (opp: RFPOpportunity | null) => void;

  // Stats
  platformStats: PlatformStats | null;
  setPlatformStats: (stats: PlatformStats) => void;

  // Active tasks
  activeTasks: Record<string, string>; // taskId → description
  addActiveTask: (taskId: string, description: string) => void;
  removeActiveTask: (taskId: string) => void;

  // Sidebar state
  sidebarOpen: boolean;
  setSidebarOpen: (open: boolean) => void;
}

const DEFAULT_FILTERS: SearchFilters = {
  query: '',
  page: 1,
  size: 20,
};

export const useAppStore = create<AppStore>((set) => ({
  searchFilters: DEFAULT_FILTERS,
  setSearchFilters: (filters) =>
    set((state) => ({ searchFilters: { ...state.searchFilters, ...filters } })),
  resetSearchFilters: () => set({ searchFilters: DEFAULT_FILTERS }),

  selectedOpportunity: null,
  setSelectedOpportunity: (opp) => set({ selectedOpportunity: opp }),

  platformStats: null,
  setPlatformStats: (stats) => set({ platformStats: stats }),

  activeTasks: {},
  addActiveTask: (taskId, description) =>
    set((state) => ({
      activeTasks: { ...state.activeTasks, [taskId]: description },
    })),
  removeActiveTask: (taskId) =>
    set((state) => {
      const { [taskId]: _, ...rest } = state.activeTasks;
      return { activeTasks: rest };
    }),

  sidebarOpen: true,
  setSidebarOpen: (open) => set({ sidebarOpen: open }),
}));
