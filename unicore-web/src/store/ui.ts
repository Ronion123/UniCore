import { create } from 'zustand';

interface UiState {
  newSessionOpen: boolean;
  openNewSession: () => void;
  closeNewSession: () => void;
}

export const useUiStore = create<UiState>((set) => ({
  newSessionOpen: false,
  openNewSession: () => set({ newSessionOpen: true }),
  closeNewSession: () => set({ newSessionOpen: false }),
}));
