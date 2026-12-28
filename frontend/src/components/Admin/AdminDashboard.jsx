import React, { useState, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiClient, extractErrorMessage } from '../../utils/apiClient';
import DataLensLogo from '../Brand/DataLensLogo';
import {
  Activity,
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Database,
  FileText,
  HardDrive,
  LogOut,
  RefreshCw,
  Search,
  Settings,
  Shield,
  ShieldCheck,
  UserCheck,
  UserX,
  Users,
} from 'lucide-react';

export function resolveDatabaseHealthStatus(databaseHealth) {
  let rawStatus = null;
  if (typeof databaseHealth === 'string') {
    rawStatus = databaseHealth;
  } else if (
    databaseHealth &&
    typeof databaseHealth === 'object' &&
    typeof databaseHealth.status === 'string'
  ) {
    rawStatus = databaseHealth.status;
  }

  const normalized = rawStatus ? rawStatus.trim().toLowerCase() : '';
  if (!normalized) {
    return { label: 'UNKNOWN', isHealthy: false };
  }

  return {
    label: normalized.toUpperCase(),
    isHealthy: normalized === 'connected' || normalized === 'ok' || normalized === 'healthy',
  };
}

export function formatStorageBytes(bytes) {
  const num = Number(bytes) || 0;
  if (num <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const idx = Math.min(Math.floor(Math.log(num) / Math.log(1024)), units.length - 1);
  const val = num / Math.pow(1024, idx);
  return `${idx === 0 ? val : val.toFixed(2)} ${units[idx]}`;
}

export default function AdminDashboard() {
  const { user: currentUser, logout } = useAuth();

  // Metrics state
  const [metrics, setMetrics] = useState(null);
  const [loadingMetrics, setLoadingMetrics] = useState(true);

  // User Directory state
  const [usersData, setUsersData] = useState({
    items: [],
    total: 0,
    page: 1,
    page_size: 10,
    total_pages: 1,
  });
  const [loadingUsers, setLoadingUsers] = useState(true);
  const [userSearch, setUserSearch] = useState('');
  const [userRoleFilter, setUserRoleFilter] = useState('');
  const [userStatusFilter, setUserStatusFilter] = useState('');
  const [userPage, setUserPage] = useState(1);
  const [mutatingUserId, setMutatingUserId] = useState(null);

  // Audit Logs state
  const [auditData, setAuditData] = useState({
    items: [],
    total: 0,
    page: 1,
    page_size: 10,
    total_pages: 1,
  });
  const [loadingAudit, setLoadingAudit] = useState(true);
  const [auditActionFilter, setAuditActionFilter] = useState('');
  const [auditEntityFilter, setAuditEntityFilter] = useState('');
  const [auditPage, setAuditPage] = useState(1);

  // Feedback banners
  const [actionSuccess, setActionSuccess] = useState('');
  const [actionError, setActionError] = useState('');

  const dbHealth = resolveDatabaseHealthStatus(metrics?.database_health);

  const fetchMetrics = useCallback(async () => {
    setLoadingMetrics(true);
    try {
      const res = await apiClient.get('/admin/metrics');
      setMetrics(res.data);
    } catch (err) {
      setActionError(extractErrorMessage(err, 'Failed to load platform metrics.'));
    } finally {
      setLoadingMetrics(false);
    }
  }, []);

  const fetchUsers = useCallback(async () => {
    setLoadingUsers(true);
    try {
      const params = {
        page: userPage,
        page_size: 10,
      };
      if (userSearch.trim()) params.search = userSearch.trim();
      if (userRoleFilter) params.role = userRoleFilter;
      if (userStatusFilter === 'active') params.is_active = true;
      if (userStatusFilter === 'inactive') params.is_active = false;

      const res = await apiClient.get('/admin/users', { params });
      setUsersData(res.data);
    } catch (err) {
      setActionError(extractErrorMessage(err, 'Failed to load user directory.'));
    } finally {
      setLoadingUsers(false);
    }
  }, [userPage, userSearch, userRoleFilter, userStatusFilter]);

  const fetchAuditLogs = useCallback(async () => {
    setLoadingAudit(true);
    try {
      const params = {
        page: auditPage,
        page_size: 10,
      };
      if (auditActionFilter.trim()) params.action = auditActionFilter.trim();
      if (auditEntityFilter.trim()) params.entity_type = auditEntityFilter.trim();

      const res = await apiClient.get('/admin/audit-logs', { params });
      setAuditData(res.data);
    } catch (err) {
      setActionError(extractErrorMessage(err, 'Failed to load security audit trail.'));
    } finally {
      setLoadingAudit(false);
    }
  }, [auditPage, auditActionFilter, auditEntityFilter]);

  useEffect(() => {
    fetchMetrics();
  }, [fetchMetrics]);

  useEffect(() => {
    fetchUsers();
  }, [fetchUsers]);

  useEffect(() => {
    fetchAuditLogs();
  }, [fetchAuditLogs]);

  const handleToggleUserStatus = async (targetUser) => {
    setActionSuccess('');
    setActionError('');
    setMutatingUserId(targetUser.id);
    const nextStatus = !targetUser.is_active;

    try {
      await apiClient.patch(`/admin/users/${targetUser.id}/status`, {
        is_active: nextStatus,
      });
      setActionSuccess(
        `User ${targetUser.email} has been ${nextStatus ? 'activated' : 'deactivated'}.`
      );
      await Promise.all([fetchUsers(), fetchMetrics(), fetchAuditLogs()]);
    } catch (err) {
      setActionError(
        extractErrorMessage(err, 'Failed to update user account status.')
      );
    } finally {
      setMutatingUserId(null);
    }
  };

  const handleToggleUserRole = async (targetUser) => {
    setActionSuccess('');
    setActionError('');
    setMutatingUserId(targetUser.id);
    const nextRole = targetUser.role === 'admin' ? 'user' : 'admin';

    try {
      await apiClient.patch(`/admin/users/${targetUser.id}/role`, {
        role: nextRole,
      });
      setActionSuccess(
        `Updated role for ${targetUser.email} from ${targetUser.role.toUpperCase()} to ${nextRole.toUpperCase()}.`
      );
      await Promise.all([fetchUsers(), fetchMetrics(), fetchAuditLogs()]);
    } catch (err) {
      setActionError(
        extractErrorMessage(err, 'Failed to update user role.')
      );
    } finally {
      setMutatingUserId(null);
    }
  };

  const refreshAll = () => {
    setActionSuccess('');
    setActionError('');
    fetchMetrics();
    fetchUsers();
    fetchAuditLogs();
  };

  return (
    <div className="min-h-screen w-full bg-surface-bg text-content-primary flex flex-col">
      {/* ── Top Navigation Bar ── */}
      <header className="sticky top-0 z-30 h-16 w-full border-b border-surface-border bg-surface-bg/95 backdrop-blur-md px-4 sm:px-8 flex items-center justify-between">
        <div className="flex items-center gap-3 sm:gap-4">
          <DataLensLogo size="md" variant="full" />
          <div className="hidden sm:block h-5 w-px bg-surface-border" />
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-brand-400/10 border border-brand-400/30 text-[11px] font-mono font-semibold uppercase tracking-wider text-brand-400">
            <Shield className="w-3.5 h-3.5" />
            Admin Control Plane
          </span>
        </div>

        <div className="flex items-center gap-2 sm:gap-3">
          <button
            type="button"
            onClick={refreshAll}
            className="btn-secondary !px-3 !py-1.5"
            title="Refresh platform telemetry"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span className="hidden md:inline">Refresh</span>
          </button>
          <Link to="/settings" className="btn-secondary !px-3 !py-1.5">
            <Settings className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Settings</span>
          </Link>
          <Link to="/app" className="btn-secondary !px-3 !py-1.5">
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>Workspace</span>
          </Link>
          <button
            type="button"
            onClick={logout}
            title="Sign out of DataLens"
            aria-label="Sign out of DataLens"
            className="min-h-[36px] min-w-[36px] flex items-center justify-center p-2 rounded-lg border border-surface-border bg-surface-card/80 text-content-muted hover:text-red-400 hover:bg-red-500/10 transition-colors"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </header>

      {/* ── Main Content ── */}
      <main className="flex-1 w-full max-w-7xl mx-auto px-4 sm:px-8 py-8 space-y-8">
        {/* Heading Banner */}
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-surface-border pb-5">
          <div>
            <p className="label-caps !text-brand-400 mb-1">PLATFORM GOVERNANCE & RBAC</p>
            <h1 className="text-xl sm:text-2xl font-bold text-content-primary tracking-tight">
              Administrative Operations Console
            </h1>
            <p className="body-xs mt-1">
              Manage workspace identities, enforce role-based access controls, monitor aggregate storage, and inspect the immutable security audit trail.
            </p>
          </div>
          <div className="flex items-center gap-2.5 self-start sm:self-auto px-3.5 py-2 rounded-xl bg-surface-card border border-surface-border">
            <Activity
              className={`w-4 h-4 ${
                dbHealth.isHealthy ? 'text-emerald-400' : 'text-amber-400'
              }`}
            />
            <div className="text-xs font-mono">
              <span className="text-content-muted">DB ENGINE: </span>
              <span
                data-testid="admin-db-health-status"
                className={`font-bold uppercase ${
                  dbHealth.isHealthy ? 'text-emerald-400' : 'text-amber-400'
                }`}
              >
                {loadingMetrics ? 'PROBING…' : dbHealth.label}
              </span>
            </div>
          </div>
        </div>

        {/* Feedback Alerts */}
        {actionSuccess && (
          <div
            role="status"
            className="p-3.5 rounded-xl bg-brand-400/10 border border-brand-400/30 flex items-center justify-between gap-3 text-xs text-brand-300"
          >
            <div className="flex items-center gap-2.5">
              <CheckCircle2 className="w-4 h-4 text-brand-400 shrink-0" />
              <span>{actionSuccess}</span>
            </div>
            <button
              type="button"
              onClick={() => setActionSuccess('')}
              className="text-[11px] font-mono text-content-muted hover:text-content-primary"
            >
              DISMISS
            </button>
          </div>
        )}

        {actionError && (
          <div
            role="alert"
            className="p-3.5 rounded-xl bg-red-500/10 border border-red-500/30 flex items-center justify-between gap-3 text-xs text-red-400"
          >
            <div className="flex items-center gap-2.5">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{actionError}</span>
            </div>
            <button
              type="button"
              onClick={() => setActionError('')}
              className="text-[11px] font-mono text-red-300 hover:text-red-200"
            >
              DISMISS
            </button>
          </div>
        )}

        {/* ── 1. Platform Metrics Strip ── */}
        <section aria-label="Platform Telemetry Metrics" className="grid grid-cols-2 lg:grid-cols-5 gap-4">
          <div className="glass-card p-4 space-y-1.5">
            <div className="flex items-center justify-between text-content-muted">
              <span className="label-caps">TOTAL USERS</span>
              <Users className="w-4 h-4 text-brand-400" />
            </div>
            <p className="text-2xl stat-number">
              {loadingMetrics ? '—' : (metrics?.total_users ?? 0).toLocaleString()}
            </p>
            <p className="text-[11px] text-content-muted">Registered accounts</p>
          </div>

          <div className="glass-card p-4 space-y-1.5">
            <div className="flex items-center justify-between text-content-muted">
              <span className="label-caps">ACTIVE ACCOUNTS</span>
              <UserCheck className="w-4 h-4 text-emerald-400" />
            </div>
            <p className="text-2xl stat-number text-emerald-400">
              {loadingMetrics ? '—' : (metrics?.active_users ?? 0).toLocaleString()}
            </p>
            <p className="text-[11px] text-content-muted">Enabled for sign-in</p>
          </div>

          <div className="glass-card p-4 space-y-1.5">
            <div className="flex items-center justify-between text-content-muted">
              <span className="label-caps">VERIFIED EMAILS</span>
              <ShieldCheck className="w-4 h-4 text-brand-400" />
            </div>
            <p className="text-2xl stat-number">
              {loadingMetrics ? '—' : (metrics?.verified_users ?? 0).toLocaleString()}
            </p>
            <p className="text-[11px] text-content-muted">OTP or OAuth verified</p>
          </div>

          <div className="glass-card p-4 space-y-1.5">
            <div className="flex items-center justify-between text-content-muted">
              <span className="label-caps">DATASETS STORED</span>
              <Database className="w-4 h-4 text-brand-400" />
            </div>
            <p className="text-2xl stat-number">
              {loadingMetrics ? '—' : (metrics?.total_datasets ?? 0).toLocaleString()}
            </p>
            <p className="text-[11px] text-content-muted">Privacy-isolated tenant assets</p>
          </div>

          <div className="glass-card p-4 space-y-1.5 col-span-2 lg:col-span-1">
            <div className="flex items-center justify-between text-content-muted">
              <span className="label-caps">STORAGE FOOTPRINT</span>
              <HardDrive className="w-4 h-4 text-brand-400" />
            </div>
            <p className="text-2xl stat-number">
              {loadingMetrics ? '—' : formatStorageBytes(metrics?.total_storage_bytes)}
            </p>
            <p className="text-[11px] text-content-muted">Aggregate dataset volume</p>
          </div>
        </section>

        {/* ── 2. User Directory & RBAC Controls ── */}
        <section className="glass-card p-6 space-y-5" aria-labelledby="user-directory-heading">
          <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4 border-b border-surface-border pb-4">
            <div>
              <div className="flex items-center gap-2">
                <Users className="w-4 h-4 text-brand-400" />
                <h2 id="user-directory-heading" className="heading-md">
                  User Directory & Role Management
                </h2>
              </div>
              <p className="body-xs mt-0.5">
                Promote or demote administrators and control account activation status. Self-mutation and last-active-admin lockout are strictly prevented.
              </p>
            </div>

            {/* Filter & Search Controls */}
            <div className="flex flex-wrap items-center gap-2.5">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-content-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="search"
                  aria-label="Search users by email or name"
                  value={userSearch}
                  onChange={(e) => {
                    setUserSearch(e.target.value);
                    setUserPage(1);
                  }}
                  placeholder="Search email or name…"
                  className="h-9 pl-8 pr-3 rounded-xl bg-surface-elevated/80 border border-surface-border
                             text-xs text-content-primary placeholder-content-muted/60
                             focus:border-brand-400 focus:outline-none w-48 sm:w-56"
                />
              </div>

              <select
                aria-label="Filter by role"
                value={userRoleFilter}
                onChange={(e) => {
                  setUserRoleFilter(e.target.value);
                  setUserPage(1);
                }}
                className="h-9 px-3 rounded-xl bg-surface-elevated/80 border border-surface-border text-xs text-content-primary focus:border-brand-400 focus:outline-none"
              >
                <option value="">All Roles</option>
                <option value="admin">Admin</option>
                <option value="user">User</option>
              </select>

              <select
                aria-label="Filter by account status"
                value={userStatusFilter}
                onChange={(e) => {
                  setUserStatusFilter(e.target.value);
                  setUserPage(1);
                }}
                className="h-9 px-3 rounded-xl bg-surface-elevated/80 border border-surface-border text-xs text-content-primary focus:border-brand-400 focus:outline-none"
              >
                <option value="">All Statuses</option>
                <option value="active">Active Only</option>
                <option value="inactive">Deactivated Only</option>
              </select>
            </div>
          </div>

          {/* User Table */}
          <div className="overflow-x-auto custom-scrollbar">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-surface-border text-[11px] font-mono uppercase text-content-muted">
                  <th className="py-2.5 px-3">User Identity</th>
                  <th className="py-2.5 px-3">Role</th>
                  <th className="py-2.5 px-3">Status</th>
                  <th className="py-2.5 px-3">Verification</th>
                  <th className="py-2.5 px-3">Created</th>
                  <th className="py-2.5 px-3 text-right">Administrative Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-border/60 text-xs">
                {loadingUsers ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-content-muted font-mono">
                      Loading user directory…
                    </td>
                  </tr>
                ) : usersData.items.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-content-muted">
                      No user accounts match the current filter criteria.
                    </td>
                  </tr>
                ) : (
                  usersData.items.map((u) => {
                    const isSelf = currentUser?.id && String(u.id) === String(currentUser.id);
                    const isMutating = mutatingUserId === u.id;

                    return (
                      <tr key={u.id} className="hover:bg-surface-elevated/30 transition-colors">
                        <td className="py-3 px-3">
                          <div className="flex items-center gap-2.5">
                            <div className="w-7 h-7 rounded-lg bg-brand-400/15 border border-brand-400/30 text-brand-300 flex items-center justify-center text-[11px] font-bold font-mono shrink-0">
                              {(u.full_name || u.email || 'U').charAt(0).toUpperCase()}
                            </div>
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                <span className="font-semibold text-content-primary truncate">
                                  {u.full_name || 'Unnamed User'}
                                </span>
                                {isSelf && (
                                  <span className="px-1.5 py-0.2 rounded bg-brand-400/20 text-brand-300 text-[9px] font-mono font-bold uppercase">
                                    YOU
                                  </span>
                                )}
                              </div>
                              <p className="text-[11px] font-mono text-content-muted truncate">
                                {u.email}
                              </p>
                            </div>
                          </div>
                        </td>

                        <td className="py-3 px-3">
                          <span
                            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-mono font-bold uppercase border ${
                              u.role === 'admin'
                                ? 'bg-brand-400/15 text-brand-300 border-brand-400/30'
                                : 'bg-surface-elevated text-content-secondary border-surface-border'
                            }`}
                          >
                            {u.role === 'admin' && <Shield className="w-2.5 h-2.5" />}
                            {u.role}
                          </span>
                        </td>

                        <td className="py-3 px-3">
                          <span
                            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-mono font-semibold border ${
                              u.is_active
                                ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/25'
                                : 'bg-red-500/10 text-red-400 border-red-500/25'
                            }`}
                          >
                            {u.is_active ? 'ACTIVE' : 'DEACTIVATED'}
                          </span>
                        </td>

                        <td className="py-3 px-3 font-mono text-[11px]">
                          {u.is_verified ? (
                            <span className="text-emerald-400">Verified</span>
                          ) : (
                            <span className="text-amber-400">Unverified</span>
                          )}
                        </td>

                        <td className="py-3 px-3 font-mono text-[11px] text-content-muted">
                          {u.created_at ? new Date(u.created_at).toLocaleDateString() : '—'}
                        </td>

                        <td className="py-3 px-3 text-right">
                          {isSelf ? (
                            <span className="text-[11px] font-mono text-content-muted italic">
                              Self-lockout protected
                            </span>
                          ) : (
                            <div className="inline-flex items-center justify-end gap-2">
                              <button
                                type="button"
                                disabled={isMutating}
                                onClick={() => handleToggleUserRole(u)}
                                className="btn-secondary !px-2.5 !py-1 !text-[11px]"
                                title={
                                  u.role === 'admin'
                                    ? 'Demote to regular user'
                                    : 'Promote to Administrator'
                                }
                              >
                                <Shield className="w-3 h-3 text-brand-400" />
                                <span>{u.role === 'admin' ? 'Demote' : 'Make Admin'}</span>
                              </button>

                              <button
                                type="button"
                                disabled={isMutating}
                                onClick={() => handleToggleUserStatus(u)}
                                className={`btn-secondary !px-2.5 !py-1 !text-[11px] ${
                                  u.is_active
                                    ? '!text-red-400 !border-red-500/30 hover:!bg-red-500/10'
                                    : '!text-emerald-400 !border-emerald-500/30 hover:!bg-emerald-500/10'
                                }`}
                              >
                                {u.is_active ? (
                                  <>
                                    <UserX className="w-3 h-3" />
                                    <span>Deactivate</span>
                                  </>
                                ) : (
                                  <>
                                    <UserCheck className="w-3 h-3" />
                                    <span>Activate</span>
                                  </>
                                )}
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          {/* User Pagination Footer */}
          <div className="pt-3 border-t border-surface-border flex items-center justify-between text-xs text-content-muted font-mono">
            <span>
              Total users: <strong className="text-content-primary">{usersData.total}</strong> • Page{' '}
              <strong className="text-content-primary">{usersData.page}</strong> of{' '}
              <strong className="text-content-primary">{usersData.total_pages}</strong>
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={userPage <= 1 || loadingUsers}
                onClick={() => setUserPage((p) => Math.max(1, p - 1))}
                className="btn-secondary !px-2.5 !py-1"
                aria-label="Previous user page"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
                <span>Prev</span>
              </button>
              <button
                type="button"
                disabled={userPage >= usersData.total_pages || loadingUsers}
                onClick={() => setUserPage((p) => p + 1)}
                className="btn-secondary !px-2.5 !py-1"
                aria-label="Next user page"
              >
                <span>Next</span>
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </section>

        {/* ── 3. Immutable Security Audit Log Viewer ── */}
        <section className="glass-card p-6 space-y-5" aria-labelledby="audit-log-heading">
          <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4 border-b border-surface-border pb-4">
            <div>
              <div className="flex items-center gap-2">
                <FileText className="w-4 h-4 text-brand-400" />
                <h2 id="audit-log-heading" className="heading-md">
                  Immutable Security Audit Trail
                </h2>
              </div>
              <p className="body-xs mt-0.5">
                Append-only operational ledger recording administrative mutations, CLI bootstrap events, and credential changes. Sensitive keys are automatically redacted.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <select
                aria-label="Filter audit logs by action"
                value={auditActionFilter}
                onChange={(e) => {
                  setAuditActionFilter(e.target.value);
                  setAuditPage(1);
                }}
                className="h-9 px-3 rounded-xl bg-surface-elevated/80 border border-surface-border text-xs text-content-primary focus:border-brand-400 focus:outline-none"
              >
                <option value="">All Actions</option>
                <option value="admin.user_role_change">admin.user_role_change</option>
                <option value="admin.user_status_change">admin.user_status_change</option>
                <option value="admin.cli_bootstrap">admin.cli_bootstrap</option>
                <option value="user.password_change">user.password_change</option>
              </select>

              <select
                aria-label="Filter audit logs by entity type"
                value={auditEntityFilter}
                onChange={(e) => {
                  setAuditEntityFilter(e.target.value);
                  setAuditPage(1);
                }}
                className="h-9 px-3 rounded-xl bg-surface-elevated/80 border border-surface-border text-xs text-content-primary focus:border-brand-400 focus:outline-none"
              >
                <option value="">All Entities</option>
                <option value="user">user</option>
                <option value="dataset">dataset</option>
              </select>
            </div>
          </div>

          <div className="overflow-x-auto custom-scrollbar">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-surface-border text-[11px] font-mono uppercase text-content-muted">
                  <th className="py-2.5 px-3">Timestamp (UTC)</th>
                  <th className="py-2.5 px-3">Action</th>
                  <th className="py-2.5 px-3">Entity</th>
                  <th className="py-2.5 px-3">Actor / IP</th>
                  <th className="py-2.5 px-3">Sanitized Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-border/60 text-xs font-mono">
                {loadingAudit ? (
                  <tr>
                    <td colSpan={5} className="py-8 text-center text-content-muted">
                      Loading security audit trail…
                    </td>
                  </tr>
                ) : auditData.items.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-8 text-center text-content-muted font-sans">
                      No audit records found matching the selected filters.
                    </td>
                  </tr>
                ) : (
                  auditData.items.map((entry) => (
                    <tr key={entry.id} className="hover:bg-surface-elevated/30 transition-colors">
                      <td className="py-3 px-3 text-[11px] text-content-secondary whitespace-nowrap">
                        {entry.created_at
                          ? new Date(entry.created_at).toISOString().replace('T', ' ').slice(0, 19)
                          : '—'}
                      </td>
                      <td className="py-3 px-3 whitespace-nowrap">
                        <span className="px-2 py-0.5 rounded-md bg-brand-400/10 border border-brand-400/25 text-brand-300 text-[11px] font-semibold">
                          {entry.action}
                        </span>
                      </td>
                      <td className="py-3 px-3 text-[11px] text-content-secondary whitespace-nowrap">
                        {entry.entity_type || '—'}
                        {entry.entity_id ? (
                          <span className="text-content-muted ml-1">
                            ({String(entry.entity_id).slice(0, 8)}…)
                          </span>
                        ) : null}
                      </td>
                      <td className="py-3 px-3 text-[11px] text-content-muted whitespace-nowrap">
                        <div>
                          {entry.user_id ? `${String(entry.user_id).slice(0, 8)}…` : 'system'}
                        </div>
                        {entry.ip_address && (
                          <div className="text-[11px] text-content-muted/70">{entry.ip_address}</div>
                        )}
                      </td>
                      <td className="py-3 px-3 text-[11px] text-content-secondary max-w-md truncate">
                        {entry.details ? JSON.stringify(entry.details) : '{}'}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {/* Audit Pagination Footer */}
          <div className="pt-3 border-t border-surface-border flex items-center justify-between text-xs text-content-muted font-mono">
            <span>
              Audit events: <strong className="text-content-primary">{auditData.total}</strong> • Page{' '}
              <strong className="text-content-primary">{auditData.page}</strong> of{' '}
              <strong className="text-content-primary">{auditData.total_pages}</strong>
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={auditPage <= 1 || loadingAudit}
                onClick={() => setAuditPage((p) => Math.max(1, p - 1))}
                className="btn-secondary !px-2.5 !py-1"
                aria-label="Previous audit page"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
                <span>Prev</span>
              </button>
              <button
                type="button"
                disabled={auditPage >= auditData.total_pages || loadingAudit}
                onClick={() => setAuditPage((p) => p + 1)}
                className="btn-secondary !px-2.5 !py-1"
                aria-label="Next audit page"
              >
                <span>Next</span>
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}

