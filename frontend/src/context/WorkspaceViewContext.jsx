import React, { createContext, useContext } from 'react';

const WorkspaceViewContext = createContext({
  activeTab: 'all',
  setActiveTab: () => {},
  openHygiene: () => {},
});

export function WorkspaceViewProvider({ value, children }) {
  return (
    <WorkspaceViewContext.Provider value={value}>
      {children}
    </WorkspaceViewContext.Provider>
  );
}

export function useWorkspaceView() {
  return useContext(WorkspaceViewContext);
}
