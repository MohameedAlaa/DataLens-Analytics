import React from 'react';
import { Navigate, Link, useLocation } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { ArrowLeft, RefreshCw, ShieldAlert } from 'lucide-react';

export default function AdminRoute({ children }) {
  const { user, isAuthenticated, loading } = useAuth();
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
        <span className="body-xs font-mono text-content-muted">Verifying administrative clearance…</span>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  if (user?.role !== 'admin') {
    return (
      <div
        className="min-h-screen w-full bg-surface-bg flex items-center justify-center p-6 text-content-primary"
        role="alert"
      >
        <div className="glass-card max-w-md w-full p-8 text-center space-y-5 border-red-500/30">
          <div className="w-12 h-12 rounded-2xl bg-red-500/10 border border-red-500/30 flex items-center justify-center mx-auto">
            <ShieldAlert className="w-6 h-6 text-red-400" />
          </div>
          <div className="space-y-1.5">
            <p className="label-caps !text-red-400">403 FORBIDDEN • RBAC POLICY</p>
            <h1 className="text-lg font-semibold text-content-primary tracking-tight">
              Administrative Privileges Required
            </h1>
            <p className="body-xs">
              Your account (<span className="font-mono text-content-secondary">{user?.email}</span>) does not hold the <span className="font-mono text-brand-300">admin</span> role required to access the Platform Administration Console.
            </p>
          </div>
          <div className="pt-2 flex items-center justify-center gap-3">
            <Link to="/app" className="btn-primary">
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>Return to Workspace</span>
            </Link>
            <Link to="/settings" className="btn-secondary">
              <span>Account Settings</span>
            </Link>
          </div>
        </div>
      </div>
    );
  }

  return children;
}

