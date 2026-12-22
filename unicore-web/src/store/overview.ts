import { create } from 'zustand';
import { api } from '../api/client';
import type { Overview } from '../api/types';

interface OverviewStore {
  data: Overview | null;
  connected: boolean;
  load: () => Promise<void>;
}

/**
 * 全局概览（导航计数 + Agent 地址 + 连接态）。Shell 每 10 秒刷新一次；
 * 总览页另外按 4 秒轮询 `/overview` 获取实时数据。
 */
export const useOverviewStore = create<OverviewStore>((set) => ({
  data: null,
  connected: true,
  load: async () => {
    try {
      const data = await api.get<Overview>('/overview');
      set({ data, connected: true });
    } catch {
      set({ connected: false });
    }
  },
}));
