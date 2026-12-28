import React, { useState, useCallback, useEffect, useRef, useMemo, lazy, Suspense } from 'react';
import Navbar from '../Navigation/Navbar';
import Sidebar from '../Navigation/Sidebar';
import ErrorBoundary from '../ErrorBoundary';
import WorkspaceHero from '../Upload/WorkspaceHero';
import { useData } from '../../context/DataContext';
import { useParams } from 'react-router-dom';
import { ReportProvider } from '../../context/ReportContext';
import { WorkspaceViewProvider } from '../../context/WorkspaceViewContext';
import PinToReportModal from '../Reports/PinToReportModal';
import ReportsView from '../Reports/ReportsView';
import { getStoredCopilotLayout, setStoredCopilotLayout, isDockingSupported, COPILOT_LAYOUT_KEY } from '../../utils/copilotLayout';


const AIInsightsSection = lazy(() => import('../Insights/AIInsightsSection'));
const Dashboard = lazy(() => import('../Dashboard/Dashboard'));
const Chatbot = lazy(() => import('../Chatbot/Chatbot'));

function SectionLoadingFallback({ title, height = 'h-36' }) {
  return (
    <div
      className={`p-5 rounded-2xl border border-surface-border bg-surface-card/50
                 flex items-center justify-center ${height} animate-pulse`}
      aria-busy="true"
      aria-label={`Loading ${title}`}
    >
      <span className="body-xs text-content-muted">{title ? `Loading ${title}...` : 'Loading...'}</span>
    </div>
  );
}

export default function DataLensWorkspace({ initialTab = 'overview' }) {
  const { datasetInfo } = useData();
  const routeParams = useParams();
  const reportIdFromRoute = routeParams?.reportId || null;
  const [activeTab, setActiveTab] = useState(reportIdFromRoute ? 'reports' : (initialTab || 'overview'));
  const [externalPrompt, setExternalPrompt] = useState(null);
  const [prefilledPrompt, setPrefilledPrompt] = useState(null);
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);
  const [isCopilotOpen, setIsCopilotOpen] = useState(false);
  const [isHygieneOpen, setIsHygieneOpen] = useState(false);
  const [layoutPreference, setLayoutPreference] = useState(() => getStoredCopilotLayout());
  const [isDesktopWide, setIsDesktopWide] = useState(() => isDockingSupported());

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return;
    const mql = window.matchMedia('(min-width: 1280px)');
    const onChange = (e) => setIsDesktopWide(e.matches);
    if (typeof mql.addEventListener === 'function') {
      mql.addEventListener('change', onChange);
      return () => mql.removeEventListener('change', onChange);
    }
    mql.addListener(onChange);
    return () => mql.removeListener(onChange);
  }, []);

  const handleToggleLayoutPreference = useCallback((nextMode) => {
    setLayoutPreference((prev) => {
      const target = nextMode || (prev === 'docked' ? 'floating' : 'docked');
      setStoredCopilotLayout(target);
      return target;
    });
  }, []);

  const effectiveLayoutMode = layoutPreference === 'docked' && isDesktopWide ? 'docked' : 'floating';
  const isCopilotDocked = effectiveLayoutMode === 'docked' && isCopilotOpen;
  const mainScrollRef = useRef(null);
  const promptTimerRef = useRef(null);
  const prefillTimerRef = useRef(null);

  const handlePromptSelect = useCallback((promptText) => {
    setExternalPrompt(promptText);
    setIsCopilotOpen(true);
    if (promptTimerRef.current) clearTimeout(promptTimerRef.current);
    promptTimerRef.current = setTimeout(() => setExternalPrompt(null), 150);
  }, []);

  const handlePrefillCopilot = useCallback((promptText) => {
    setPrefilledPrompt(promptText);
    setIsCopilotOpen(true);
    if (prefillTimerRef.current) clearTimeout(prefillTimerRef.current);
    prefillTimerRef.current = setTimeout(() => setPrefilledPrompt(null), 300);
  }, []);

  useEffect(() => {
    return () => {
      if (promptTimerRef.current) clearTimeout(promptTimerRef.current);
      if (prefillTimerRef.current) clearTimeout(prefillTimerRef.current);
    };
  }, []);

  // Return to overview and close hygiene drawer if active dataset is cleared
  useEffect(() => {
    if (!datasetInfo) {
      setIsHygieneOpen(false);
      if (activeTab === 'visualizations' || activeTab === 'dataset') {
        setActiveTab('overview');
      }
    }
  }, [datasetInfo, activeTab]);

  // Switch to Data Table view when Copilot token chip requests column highlight
  useEffect(() => {
    const onHighlightCol = () => {
      setActiveTab('dataset');
    };
    window.addEventListener('datalens:highlight-column', onHighlightCol);
    return () => window.removeEventListener('datalens:highlight-column', onHighlightCol);
  }, []);

  // Scroll workspace canvas to top when switching focused views
  useEffect(() => {
    if (mainScrollRef.current) {
      mainScrollRef.current.scrollTop = 0;
    }
  }, [activeTab]);

  // Focused Workspace Navigation handler
  const handleNavClick = useCallback((id) => {
    if (id === 'copilot') {
      setIsCopilotOpen(true);
      return;
    }
    setActiveTab(id);
  }, []);

  // Navbar Copilot toggle prefers docked mode on wide desktops when no explicit choice is saved yet
  const handleNavbarCopilotToggle = useCallback(() => {
    setIsCopilotOpen((prev) => {
      const next = !prev;
      if (next && isDesktopWide) {
        try {
          if (typeof window !== 'undefined' && window.localStorage && !window.localStorage.getItem(COPILOT_LAYOUT_KEY)) {
            setLayoutPreference('docked');
            setStoredCopilotLayout('docked');
          }
        } catch {
          // Safe fallback
        }
      }
      return next;
    });
  }, [isDesktopWide]);

  const workspaceViewValue = useMemo(
    () => ({
      activeTab,
      setActiveTab: handleNavClick,
      openHygiene: () => setIsHygieneOpen(true),
    }),
    [activeTab, handleNavClick]
  );

  return (
    <ReportProvider>
      <WorkspaceViewProvider value={workspaceViewValue}>
      <div className="h-screen h-[100dvh] max-h-[100dvh] bg-surface-bg text-content-primary flex flex-col font-sans overflow-hidden">
        <PinToReportModal onViewReport={() => setActiveTab('reports')} />
      {/* Top Application Navbar */}
      <ErrorBoundary title="Navigation Bar">
        <Navbar
          activeTab={activeTab}
          setActiveTab={handleNavClick}
          onToggleMobileSidebar={() => setIsMobileSidebarOpen((prev) => !prev)}
          onToggleCopilot={handleNavbarCopilotToggle}
          isCopilotOpen={isCopilotOpen}
          isHygieneOpen={isHygieneOpen}
          onOpenHygiene={() => setIsHygieneOpen(true)}
          onCloseHygiene={() => setIsHygieneOpen(false)}
        />
      </ErrorBoundary>

      {/* Main Workspace Layout (Sidebar + Focused Canvas + Docked/Overlay Copilot) */}
      <div className="flex flex-1 min-h-0 h-full overflow-hidden relative">
        {/* Left Sidebar (Desktop + Mobile Drawer) */}
        <ErrorBoundary title="Workspace Sidebar">
          <Sidebar
            activeTab={activeTab}
            setActiveTab={handleNavClick}
            isOpenMobile={isMobileSidebarOpen}
            onCloseMobile={() => setIsMobileSidebarOpen(false)}
            hasDataset={Boolean(datasetInfo)}
          />
        </ErrorBoundary>

        {/* Center Main Canvas - focused view rendering */}
        <main
          ref={mainScrollRef}
          className="flex-1 min-w-0 h-full overflow-y-auto custom-scrollbar
                     px-4 py-5 md:px-6 lg:px-7 space-y-5"
        >
          {activeTab === 'reports' ? (
            <ErrorBoundary title="Reports View">
              <ReportsView initialReportId={reportIdFromRoute} />
            </ErrorBoundary>
          ) : !datasetInfo ? (
            <WorkspaceHero />
          ) : (
            <>
              {(activeTab === 'overview' || activeTab === 'all') && (
                <div id="ai-insights">
                  <ErrorBoundary title="AI Insights Section">
                    <Suspense fallback={<SectionLoadingFallback title="AI Insights" height="h-28" />}>
                      <AIInsightsSection onPromptSelect={handlePromptSelect} />
                    </Suspense>
                  </ErrorBoundary>
                </div>
              )}
              <ErrorBoundary title="Analytics Dashboard">
                <Suspense fallback={<SectionLoadingFallback title="Dashboard" height="h-64" />}>
                  <Dashboard onPrefillCopilot={handlePrefillCopilot} isCopilotDocked={isCopilotDocked} />
                </Suspense>
              </ErrorBoundary>
            </>
          )}
        </main>

        {/* Docked (>=1280px) or Floating/Sheet AI Copilot Experience */}
        <ErrorBoundary title="AI Copilot">
          <Suspense fallback={null}>
            <Chatbot
              isOpen={isCopilotOpen}
              onToggle={() => setIsCopilotOpen((prev) => !prev)}
              onClose={() => setIsCopilotOpen(false)}
              externalPrompt={externalPrompt}
              prefilledPrompt={prefilledPrompt}
              layoutPreference={layoutPreference}
              effectiveLayoutMode={effectiveLayoutMode}
              isDesktopWide={isDesktopWide}
              onToggleLayoutPreference={handleToggleLayoutPreference}
            />
          </Suspense>
        </ErrorBoundary>
      </div>
    </div>
      </WorkspaceViewProvider>
    </ReportProvider>
  );
}
