import React, { useState, useEffect, useCallback } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiClient, extractErrorMessage } from '../../utils/apiClient';
import DataLensLogo from '../Brand/DataLensLogo';
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Eye,
  EyeOff,
  KeyRound,
  Link2,
  Lock,
  LogOut,
  Mail,
  RefreshCw,
  Shield,
  ShieldCheck,
  User as UserIcon,
} from 'lucide-react';

export default function SettingsPage() {
  const { user, updateUser, logout, logoutAll } = useAuth();
  const navigate = useNavigate();

  const [profile, setProfile] = useState(null);
  const [loadingProfile, setLoadingProfile] = useState(true);
  const [profileError, setProfileError] = useState('');

  // Profile form state
  const [fullName, setFullName] = useState('');
  const [savingProfile, setSavingProfile] = useState(false);
  const [profileUpdateSuccess, setProfileUpdateSuccess] = useState('');
  const [profileUpdateError, setProfileUpdateError] = useState('');

  // Password form state
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showCurrentPw, setShowCurrentPw] = useState(false);
  const [showNewPw, setShowNewPw] = useState(false);
  const [savingPassword, setSavingPassword] = useState(false);
  const [passwordSuccess, setPasswordSuccess] = useState('');
  const [passwordError, setPasswordError] = useState('');

  // Session revocation state
  const [revokingSessions, setRevokingSessions] = useState(false);

  const fetchProfile = useCallback(async () => {
    setLoadingProfile(true);
    setProfileError('');
    try {
      const res = await apiClient.get('/settings/profile');
      const data = res.data;
      setProfile(data);
      setFullName(data.full_name || '');
    } catch (err) {
      setProfileError(extractErrorMessage(err, 'Failed to load account settings.'));
    } finally {
      setLoadingProfile(false);
    }
  }, []);

  useEffect(() => {
    fetchProfile();
  }, [fetchProfile]);

  const handleProfileSubmit = async (e) => {
    e.preventDefault();
    setProfileUpdateSuccess('');
    setProfileUpdateError('');

    const trimmed = fullName.trim();
    if (!trimmed) {
      setProfileUpdateError('Full name cannot be blank.');
      return;
    }
    if (trimmed.length > 100) {
      setProfileUpdateError('Full name must not exceed 100 characters.');
      return;
    }

    setSavingProfile(true);
    try {
      const res = await apiClient.patch('/settings/profile', { full_name: trimmed });
      const updated = res.data;
      setProfile(updated);
      setFullName(updated.full_name || trimmed);
      updateUser({ full_name: updated.full_name });
      setProfileUpdateSuccess('Profile updated.');
    } catch (err) {
      setProfileUpdateError(extractErrorMessage(err, 'Failed to update profile.'));
    } finally {
      setSavingProfile(false);
    }
  };

  const handlePasswordSubmit = async (e) => {
    e.preventDefault();
    setPasswordSuccess('');
    setPasswordError('');

    if (!currentPassword) {
      setPasswordError('Current password is required.');
      return;
    }
    if (newPassword.length < 8) {
      setPasswordError('New password must be at least 8 characters long.');
      return;
    }
    if (newPassword.length > 128) {
      setPasswordError('New password must not exceed 128 characters.');
      return;
    }
    if (newPassword === currentPassword) {
      setPasswordError('New password must be different from your current password.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setPasswordError('New password and confirmation do not match.');
      return;
    }

    setSavingPassword(true);
    try {
      const res = await apiClient.post('/settings/change-password', {
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setPasswordSuccess(
        res.data?.message ||
          'Password updated. All active refresh sessions have been revoked.'
      );
    } catch (err) {
      setPasswordError(extractErrorMessage(err, 'Failed to change password.'));
    } finally {
      setSavingPassword(false);
    }
  };

  const handleRevokeAllSessions = async () => {
    setRevokingSessions(true);
    try {
      await logoutAll();
      navigate('/login', {
        replace: true,
        state: { notice: 'All active sessions have been revoked. Please sign in again.' },
      });
    } finally {
      setRevokingSessions(false);
    }
  };

  const displayUser = profile || user || {};
  const isAdmin = displayUser.role === 'admin';
  const hasLocalPassword = profile ? Boolean(profile.has_local_password) : true;
  const linkedAccounts = profile?.linked_accounts || [];

  return (
    <div className="min-h-screen w-full bg-surface-bg text-content-primary flex flex-col">
      {/* ── Top Navigation Header ── */}
      <header className="sticky top-0 z-30 h-16 w-full border-b border-surface-border bg-surface-bg/95 backdrop-blur-md px-4 sm:px-8 flex items-center justify-between">
        <div className="flex items-center gap-3 sm:gap-4">
          <DataLensLogo size="md" variant="full" />
          <div className="hidden sm:block h-5 w-px bg-surface-border" />
          <span className="hidden sm:inline-block label-caps !text-brand-400">
            Account & Security Settings
          </span>
        </div>

        <div className="flex items-center gap-2 sm:gap-3">
          {isAdmin && (
            <Link
              to="/admin"
              className="btn-secondary !px-3 !py-1.5 text-brand-400 border-brand-500/30 hover:border-brand-400/60"
            >
              <Shield className="w-3.5 h-3.5 text-brand-400" />
              <span className="hidden xs:inline">Admin Portal</span>
            </Link>
          )}
          <Link to="/app" className="btn-secondary !px-3 !py-1.5">
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>Back to Workspace</span>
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

      {/* ── Main Content Container ── */}
      <main className="flex-1 w-full max-w-4xl mx-auto px-4 sm:px-8 py-8 space-y-6">
        {/* Page Heading */}
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-surface-border pb-5">
          <div>
            <p className="label-caps !text-brand-400 mb-1">Your account</p>
            <h1 className="text-xl sm:text-2xl font-semibold text-content-primary tracking-tight">
              Account Settings
            </h1>
            <p className="body-xs mt-1">
              Manage your workspace identity, linked authentication providers, and Argon2id security credentials.
            </p>
          </div>
          {displayUser.email && (
            <div className="flex items-center gap-3 px-4 py-2.5 rounded-2xl bg-surface-card border border-surface-border self-start sm:self-auto">
              <div className="w-9 h-9 rounded-xl bg-brand-400/15 border border-brand-400/30 text-brand-300 flex items-center justify-center text-sm font-semibold font-mono">
                {(displayUser.full_name || displayUser.email || 'U').charAt(0).toUpperCase()}
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold text-content-primary truncate max-w-[180px]">
                    {displayUser.full_name || 'Workspace User'}
                  </span>
                  <span
                    className={`px-2 py-0.5 text-[11px] font-mono font-semibold capitalize rounded-md border ${
                      isAdmin
                        ? 'bg-brand-400/15 text-brand-300 border-brand-400/30'
                        : 'bg-surface-elevated text-content-secondary border-surface-border'
                    }`}
                  >
                    {displayUser.role || 'user'}
                  </span>
                </div>
                <p className="text-[11px] font-mono text-content-muted truncate max-w-[220px]">
                  {displayUser.email}
                </p>
              </div>
            </div>
          )}
        </div>

        {/* Loading / Top-level Error State */}
        {loadingProfile ? (
          <div
            role="status"
            className="glass-card p-8 flex flex-col items-center justify-center gap-3 text-content-secondary"
          >
            <RefreshCw className="w-5 h-5 text-brand-400 animate-spin" />
            <span className="body-xs font-mono">Loading profile configuration…</span>
          </div>
        ) : profileError ? (
          <div
            role="alert"
            className="glass-card p-6 border-red-500/30 bg-red-500/5 flex items-center justify-between gap-4"
          >
            <div className="flex items-center gap-3 text-red-400 text-xs">
              <AlertCircle className="w-5 h-5 shrink-0" />
              <span>{profileError}</span>
            </div>
            <button type="button" onClick={fetchProfile} className="btn-secondary">
              <RefreshCw className="w-3.5 h-3.5" />
              <span>Retry</span>
            </button>
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            {/* ── Left Column: Profile Identity & Linked Providers ── */}
            <div className="lg:col-span-6 space-y-6">
              {/* 1. Profile Identity Card */}
              <section className="glass-card p-6 space-y-5" aria-labelledby="profile-identity-heading">
                <div className="flex items-center justify-between border-b border-surface-border pb-3.5">
                  <div className="flex items-center gap-2.5">
                    <UserIcon className="w-4 h-4 text-brand-400" />
                    <h2 id="profile-identity-heading" className="heading-sm">
                      Profile Identity
                    </h2>
                  </div>
                  {displayUser.is_verified && (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-500/10 border border-emerald-500/25 text-[11px] font-mono font-semibold text-emerald-400">
                      <ShieldCheck className="w-3 h-3" />
                      Verified
                    </span>
                  )}
                </div>

                {profileUpdateSuccess && (
                  <div
                    role="status"
                    className="p-3 rounded-xl bg-brand-400/10 border border-brand-400/30 flex items-center gap-2 text-xs text-brand-300"
                  >
                    <CheckCircle2 className="w-4 h-4 text-brand-400 shrink-0" />
                    <span>{profileUpdateSuccess}</span>
                  </div>
                )}

                {profileUpdateError && (
                  <div
                    role="alert"
                    className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 flex items-center gap-2 text-xs text-red-400"
                  >
                    <AlertCircle className="w-4 h-4 shrink-0" />
                    <span>{profileUpdateError}</span>
                  </div>
                )}

                <form onSubmit={handleProfileSubmit} className="space-y-4" noValidate>
                  <div>
                    <label
                      htmlFor="settings-email"
                      className="block text-xs font-semibold text-content-secondary mb-1.5"
                    >
                      Email Address (Immutable)
                    </label>
                    <div className="relative">
                      <Mail className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                      <input
                        id="settings-email"
                        type="email"
                        disabled
                        readOnly
                        value={displayUser.email || ''}
                        className="w-full h-10 pl-10 pr-3.5 rounded-xl bg-surface-bg/70 border border-surface-border
                                   text-xs font-mono text-content-muted cursor-not-allowed"
                      />
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor="settings-full-name"
                      className="block text-xs font-semibold text-content-secondary mb-1.5"
                    >
                      Full Name
                    </label>
                    <div className="relative">
                      <UserIcon className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                      <input
                        id="settings-full-name"
                        type="text"
                        required
                        maxLength={100}
                        value={fullName}
                        onChange={(e) => setFullName(e.target.value)}
                        placeholder="Enter your display name"
                        className="w-full h-10 pl-10 pr-3.5 rounded-xl bg-surface-elevated/70 border border-surface-border
                                   text-xs text-content-primary placeholder-content-muted/60
                                   focus:border-brand-400 focus:ring-1 focus:ring-brand-400/40 focus:outline-none"
                      />
                    </div>
                  </div>

                  <div className="pt-1 flex items-center justify-between">
                    <span className="text-[11px] font-mono text-content-muted">
                      Role: <strong className="text-content-secondary capitalize">{displayUser.role || 'user'}</strong>
                    </span>
                    <button type="submit" disabled={savingProfile} className="btn-primary">
                      {savingProfile ? (
                        <>
                          <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                          <span>Saving…</span>
                        </>
                      ) : (
                        <span>Save Profile</span>
                      )}
                    </button>
                  </div>
                </form>
              </section>

              {/* 2. Linked Authentication Accounts & Session Control Card */}
              <section className="glass-card p-6 space-y-5" aria-labelledby="linked-accounts-heading">
                <div className="flex items-center gap-2.5 border-b border-surface-border pb-3.5">
                  <Link2 className="w-4 h-4 text-brand-400" />
                  <h2 id="linked-accounts-heading" className="heading-sm">
                    Authentication Providers & Sessions
                  </h2>
                </div>

                <div className="space-y-2.5">
                  {/* Local Password Status */}
                  <div className="flex items-center justify-between p-3 rounded-xl bg-surface-elevated/50 border border-surface-border">
                    <div className="flex items-center gap-2.5">
                      <KeyRound className="w-4 h-4 text-brand-400" />
                      <div>
                        <p className="text-xs font-semibold text-content-primary">
                          Local Argon2id Password
                        </p>
                        <p className="text-[11px] text-content-muted">
                          Direct email & password sign-in
                        </p>
                      </div>
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded-md text-[11px] font-mono font-semibold border ${
                        hasLocalPassword
                          ? 'bg-brand-400/10 text-brand-300 border-brand-400/30'
                          : 'bg-surface-card text-content-muted border-surface-border'
                      }`}
                    >
                      {hasLocalPassword ? 'CONFIGURED' : 'OAUTH ONLY'}
                    </span>
                  </div>

                  {/* OAuth Linked Providers */}
                  {linkedAccounts.length > 0 ? (
                    linkedAccounts.map((acct, idx) => (
                      <div
                        key={`${acct.provider}-${idx}`}
                        className="flex items-center justify-between p-3 rounded-xl bg-surface-elevated/50 border border-surface-border"
                      >
                        <div>
                          <p className="text-xs font-semibold text-content-primary capitalize font-mono">
                            {acct.provider} OAuth 2.0
                          </p>
                          <p className="text-[11px] text-content-muted">
                            Linked{' '}
                            {acct.created_at
                              ? new Date(acct.created_at).toLocaleDateString()
                              : 'verified provider'}
                          </p>
                        </div>
                        <span className="px-2 py-0.5 rounded-md text-[11px] font-mono font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/25">
                          Connected
                        </span>
                      </div>
                    ))
                  ) : (
                    <p className="text-[11px] text-content-muted px-1">
                      No external OAuth providers linked to this account.
                    </p>
                  )}
                </div>

                {/* Active Refresh Sessions Revocation */}
                <div className="pt-3 border-t border-surface-border flex items-center justify-between gap-3">
                  <div>
                    <p className="text-xs font-semibold text-content-primary">
                      Global Session Revocation
                    </p>
                    <p className="text-[11px] text-content-muted">
                      Sign out and invalidate all active refresh sessions across devices.
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={revokingSessions}
                    onClick={handleRevokeAllSessions}
                    className="btn-secondary !text-red-400 !border-red-500/30 hover:!bg-red-500/10 shrink-0"
                  >
                    <LogOut className="w-3.5 h-3.5" />
                    <span>{revokingSessions ? 'Revoking…' : 'Sign Out All'}</span>
                  </button>
                </div>
              </section>
            </div>

            {/* ── Right Column: Password Change Card ── */}
            <div className="lg:col-span-6">
              <section className="glass-card p-6 space-y-5" aria-labelledby="change-password-heading">
                <div className="flex items-center gap-2.5 border-b border-surface-border pb-3.5">
                  <Lock className="w-4 h-4 text-brand-400" />
                  <h2 id="change-password-heading" className="heading-sm">
                    Change Password
                  </h2>
                </div>

                {!hasLocalPassword ? (
                  <div
                    role="note"
                    className="p-4 rounded-xl bg-surface-elevated/60 border border-surface-border space-y-2"
                  >
                    <p className="text-xs font-semibold text-content-primary">
                      External OAuth Authentication Active
                    </p>
                    <p className="body-xs">
                      This account authenticates via a linked OAuth provider (such as Google) and does not have a local password configured. Password rotation is managed directly by your identity provider.
                    </p>
                  </div>
                ) : (
                  <>
                    <p className="body-xs">
                      Updating your password re-hashes credentials with Argon2id, records an immutable security audit event, and revokes all active refresh sessions.
                    </p>

                    {passwordSuccess && (
                      <div
                        role="status"
                        className="p-3.5 rounded-xl bg-brand-400/10 border border-brand-400/30 space-y-2 text-xs text-brand-300"
                      >
                        <div className="flex items-start gap-2">
                          <CheckCircle2 className="w-4 h-4 text-brand-400 shrink-0 mt-0.5" />
                          <span>{passwordSuccess}</span>
                        </div>
                        <div className="pt-1">
                          <Link
                            to="/login"
                            onClick={logout}
                            className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-brand-400 hover:text-brand-300 underline"
                          >
                            Sign in again with your new password
                          </Link>
                        </div>
                      </div>
                    )}

                    {passwordError && (
                      <div
                        role="alert"
                        className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 flex items-center gap-2 text-xs text-red-400"
                      >
                        <AlertCircle className="w-4 h-4 shrink-0" />
                        <span>{passwordError}</span>
                      </div>
                    )}

                    <form onSubmit={handlePasswordSubmit} className="space-y-4" noValidate>
                      <div>
                        <label
                          htmlFor="current-password"
                          className="block text-xs font-semibold text-content-secondary mb-1.5"
                        >
                          Current Password
                        </label>
                        <div className="relative">
                          <Lock className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                          <input
                            id="current-password"
                            type={showCurrentPw ? 'text' : 'password'}
                            autoComplete="current-password"
                            required
                            value={currentPassword}
                            onChange={(e) => setCurrentPassword(e.target.value)}
                            placeholder="••••••••••••"
                            className="w-full h-10 pl-10 pr-10 rounded-xl bg-surface-elevated/70 border border-surface-border
                                       text-xs font-mono text-content-primary placeholder-content-muted/60
                                       focus:border-brand-400 focus:ring-1 focus:ring-brand-400/40 focus:outline-none"
                          />
                          <button
                            type="button"
                            onClick={() => setShowCurrentPw(!showCurrentPw)}
                            aria-label={showCurrentPw ? 'Hide current password' : 'Show current password'}
                            className="absolute right-3 top-1/2 -translate-y-1/2 p-1 text-content-muted hover:text-content-primary"
                          >
                            {showCurrentPw ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                          </button>
                        </div>
                      </div>

                      <div>
                        <label
                          htmlFor="new-password"
                          className="block text-xs font-semibold text-content-secondary mb-1.5"
                        >
                          New Password (8–128 characters)
                        </label>
                        <div className="relative">
                          <KeyRound className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                          <input
                            id="new-password"
                            type={showNewPw ? 'text' : 'password'}
                            autoComplete="new-password"
                            required
                            minLength={8}
                            maxLength={128}
                            value={newPassword}
                            onChange={(e) => setNewPassword(e.target.value)}
                            placeholder="••••••••••••"
                            className="w-full h-10 pl-10 pr-10 rounded-xl bg-surface-elevated/70 border border-surface-border
                                       text-xs font-mono text-content-primary placeholder-content-muted/60
                                       focus:border-brand-400 focus:ring-1 focus:ring-brand-400/40 focus:outline-none"
                          />
                          <button
                            type="button"
                            onClick={() => setShowNewPw(!showNewPw)}
                            aria-label={showNewPw ? 'Hide new password' : 'Show new password'}
                            className="absolute right-3 top-1/2 -translate-y-1/2 p-1 text-content-muted hover:text-content-primary"
                          >
                            {showNewPw ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                          </button>
                        </div>
                      </div>

                      <div>
                        <label
                          htmlFor="confirm-password"
                          className="block text-xs font-semibold text-content-secondary mb-1.5"
                        >
                          Confirm New Password
                        </label>
                        <div className="relative">
                          <KeyRound className="w-4 h-4 text-content-muted absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                          <input
                            id="confirm-password"
                            type={showNewPw ? 'text' : 'password'}
                            autoComplete="new-password"
                            required
                            minLength={8}
                            maxLength={128}
                            value={confirmPassword}
                            onChange={(e) => setConfirmPassword(e.target.value)}
                            placeholder="••••••••••••"
                            className="w-full h-10 pl-10 pr-3.5 rounded-xl bg-surface-elevated/70 border border-surface-border
                                       text-xs font-mono text-content-primary placeholder-content-muted/60
                                       focus:border-brand-400 focus:ring-1 focus:ring-brand-400/40 focus:outline-none"
                          />
                        </div>
                      </div>

                      <div className="pt-1 flex justify-end">
                        <button type="submit" disabled={savingPassword} className="btn-primary">
                          {savingPassword ? (
                            <>
                              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                              <span>Updating Password…</span>
                            </>
                          ) : (
                            <span>Update Password</span>
                          )}
                        </button>
                      </div>
                    </form>
                  </>
                )}
              </section>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

