import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import './index.css';
import { AuthProvider } from './context/AuthContext';
import { DataProvider } from './context/DataContext';

// A deployment deletes the old lazy chunks, so a tab opened before it must reload to get the new ones.
// At most once a minute, so a chunk that stays broken cannot cause a reload loop.
window.addEventListener('vite:preloadError', () => {
  const lastReload = Number(sessionStorage.getItem('datalens_chunk_reload_at'));
  if (Date.now() - lastReload < 60_000) return;
  sessionStorage.setItem('datalens_chunk_reload_at', String(Date.now()));
  window.location.reload();
});

const root = ReactDOM.createRoot(document.getElementById('root'));
root.render(
  <React.StrictMode>
    <AuthProvider>
      <DataProvider>
        <App />
      </DataProvider>
    </AuthProvider>
  </React.StrictMode>
);
