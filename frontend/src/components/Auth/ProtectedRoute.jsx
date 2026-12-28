import React from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { RefreshCw } from 'lucide-react';

export default function ProtectedRoute({ children }) {
  const { isAuthenticated, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div
        className="min-h-screen w-full bg-surface-bg flex flex-col items-center justify-center gap-3 text-content-primary"
        role="status"
        aria-live="polite"
      >
        <div className="p-3 rounded-2xl bg-surface-card border border-surface-border shadow-elevated flex items-center justify-center">
          <RefreshCw className="w-6 h-6 text-brand-400 animate-spin" />
        </div>
        <span className="body-xs font-mono text-content-muted">Initializing DataLens session…</span>
      </div>
    );
  }

  if (!isAuthenticated) {
    // Redirect to login preserving destination location for post-login return
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return children;
}
