import React, { useEffect } from 'react';
import { Link } from 'react-router-dom';
import {
  LayoutDashboard,
  PieChart,
  Table,
  FileText,
  Settings,
  Shield,
  LogOut,
  X
} from 'lucide-react';
import Filters from '../Filters/Filters';
import DatasetNavigator from './DatasetNavigator';
import { useAuth } from '../../context/AuthContext';

const MAIN_NAV_ITEMS = [
  { id: 'overview',       label: 'Overview',       icon: LayoutDashboard, requiresDataset: false },
  { id: 'visualizations', label: 'Visualizations', icon: PieChart,        requiresDataset: true },
  { id: 'dataset',        label: 'Data Table',     icon: Table,           requiresDataset: true },
  { id: 'reports',        label: 'Reports',        icon: FileText,        requiresDataset: false },
];

/**
 * Focused Analytical Command Sidebar (Option B)
 * Information Architecture:
 * 1. Workspace Views (Overview, Visualizations, Data Table, Reports)
 * 2. Multi-Dataset Navigator & Global Filters
 * 3. Platform Controls (Settings, Admin Portal for admins)
 */
export default function Sidebar({ activeTab, setActiveTab, isOpenMobile = false, onCloseMobile, hasDataset = true }) {
  const { user, logout } = useAuth();
  const isAdmin = user?.role === 'admin';

  useEffect(() => {
    if (!isOpenMobile || !onCloseMobile) return;
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        onCloseMobile();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpenMobile, onCloseMobile]);

  const sidebarContent = (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Scrollable Navigation & Filter Center */}
      <div className="flex-1 overflow-y-auto custom-scrollbar px-3 py-3 space-y-3">
        {/* ── Workspace Views ─────────────────────────────── */}
        <div>
          <p className="label-caps px-2 mb-1.5">Workspace Views</p>
          <nav className="space-y-1" aria-label="Workspace Navigation">
            {MAIN_NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isDisabled = Boolean(item.requiresDataset && !hasDataset);
              const isActive = activeTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  disabled={isDisabled}
                  aria-current={isActive ? 'page' : undefined}
                  title={isDisabled ? 'Upload or select a dataset first' : item.label}
                  onClick={() => {
                    if (isDisabled) return;
                    setActiveTab(item.id);
                    if (onCloseMobile) onCloseMobile();
                  }}
                  className={`
                    w-full flex items-center justify-between
                    min-h-[36px] md:min-h-[32px] px-2.5 py-1.5 rounded-lg text-[13px] font-medium
                    transition-colors duration-150 text-left
                    focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400
                    ${isDisabled
                      ? 'text-content-muted/50 border border-transparent cursor-not-allowed'
                      : isActive
                        ? 'bg-brand-400/12 text-brand-400 border border-brand-400/40 font-semibold'
                        : 'text-content-secondary hover:bg-surface-elevated hover:text-content-primary border border-transparent'
                    }
                  `}
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <Icon className={`w-4 h-4 shrink-0 ${isActive && !isDisabled ? 'text-brand-400' : 'text-content-muted'}`} />
                    <span className="truncate">{item.label}</span>
                  </span>
                </button>
              );
            })}
          </nav>
        </div>

        {/* ── Divider ────────────────────────────────────── */}
        <div className="border-t border-surface-border/70" />

        {/* ── Multi-Dataset Navigator (WP 5.1 / DL-GAP-12) ── */}
        <div>
          <DatasetNavigator />
        </div>

        {/* ── Divider ────────────────────────────────────── */}
        <div className="border-t border-surface-border/70" />

        {/* ── Filter Control Center ──────────────────────── */}
        <div>
          <Filters />
        </div>

        {/* ── Divider ────────────────────────────────────── */}
        <div className="border-t border-surface-border/70" />

        {/* ── Platform & Governance ──────────────────────── */}
        <div>
          <p className="label-caps px-2 mb-1.5">Platform</p>
          <nav className="space-y-1" aria-label="Platform Navigation">
            <Link
              to="/settings"
              onClick={() => {
                if (onCloseMobile) onCloseMobile();
              }}
              className="w-full flex items-center justify-between
                         min-h-[36px] md:min-h-[32px] px-2.5 py-1.5 rounded-lg text-[13px] font-medium
                         text-content-secondary hover:bg-surface-elevated hover:text-content-primary
                         border border-transparent transition-colors duration-150
                         focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
            >
              <span className="flex items-center gap-2.5 min-w-0">
                <Settings className="w-4 h-4 shrink-0 text-content-muted" />
                <span className="truncate">Settings</span>
              </span>
            </Link>

            {isAdmin && (
              <Link
                to="/admin"
                onClick={() => {
                  if (onCloseMobile) onCloseMobile();
                }}
                className="w-full flex items-center justify-between
                           min-h-[36px] md:min-h-[32px] px-2.5 py-1.5 rounded-lg text-[13px] font-medium
                           text-content-secondary hover:bg-surface-elevated hover:text-content-primary
                           border border-transparent transition-colors duration-150
                           focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              >
                <span className="flex items-center gap-2.5 min-w-0">
                  <Shield className="w-4 h-4 shrink-0 text-brand-400" />
                  <span className="truncate">Admin Portal</span>
                </span>
                <span className="ml-1 shrink-0 px-1.5 py-px text-[11px] font-mono font-semibold rounded bg-brand-400/15 text-brand-400 border border-brand-400/30">
                  RBAC
                </span>
              </Link>
            )}

            {user && (
              <button
                type="button"
                onClick={() => {
                  if (onCloseMobile) onCloseMobile();
                  if (logout) logout();
                }}
                aria-label="Sign out from drawer"
                className="md:hidden w-full flex items-center justify-between
                           min-h-[40px] px-2.5 py-1.5 rounded-lg text-[13px] font-medium
                           text-red-400 hover:bg-red-500/10
                           border border-transparent transition-colors duration-150
                           focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 text-left"
              >
                <span className="flex items-center gap-2.5 min-w-0">
                  <LogOut className="w-4 h-4 shrink-0" />
                  <span className="truncate">Sign out</span>
                </span>
              </button>
            )}
          </nav>
        </div>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop Sidebar */}
      <aside
        className="hidden md:flex w-60 lg:w-64 shrink-0 flex-col
                   border-r border-surface-border bg-surface-card
                   h-full max-h-full overflow-hidden select-none"
      >
        {sidebarContent}
      </aside>

      {/* Mobile Drawer */}
      {isOpenMobile && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Mobile Navigation Drawer"
          className="fixed inset-0 z-50 flex md:hidden bg-black/70 backdrop-blur-sm"
        >
          <aside className="w-72 max-w-[85vw] h-full h-[100dvh] max-h-[100dvh] bg-surface-card border-r border-surface-border flex flex-col shadow-2xl overflow-hidden">
            <div className="px-4 py-3 border-b border-surface-border flex items-center justify-between shrink-0">
              <span className="text-[13px] font-semibold text-content-primary">Menu & Filters</span>
              <button
                type="button"
                onClick={onCloseMobile}
                aria-label="Close menu"
                className="min-h-[40px] min-w-[40px] inline-flex items-center justify-center rounded-lg text-content-muted hover:text-content-primary hover:bg-surface-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            {sidebarContent}
          </aside>
          <div className="flex-1" onClick={onCloseMobile} aria-hidden="true" />
        </div>
      )}
    </>
  );
}
