import React from 'react';
import { AlertCircle, RefreshCw } from 'lucide-react';

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, errorInfo) {
    // Graceful error logging without exposing secrets
    console.error('ErrorBoundary caught an error:', error?.message || error, errorInfo?.componentStack);
  }

  handleReset = () => {
    this.setState({ hasError: false, error: null });
    if (this.props.onReset) {
      this.props.onReset();
    }
  };

  handleReload = () => {
    if (typeof window !== 'undefined' && window.location) {
      window.location.reload();
    }
  };

  render() {
    if (this.state.hasError) {
      if (this.props.fallback) {
        return this.props.fallback;
      }

      const isRoot = Boolean(this.props.isRoot);
      const containerClass = isRoot
        ? 'min-h-screen bg-surface-bg text-content-primary flex items-center justify-center p-6'
        : 'my-4';

      return (
        <div className={containerClass} role="alert" data-testid="error-boundary-fallback">
          <div className="p-6 rounded-2xl border border-red-500/20 bg-red-500/5 text-center space-y-3 max-w-lg w-full mx-auto">
            <div className="flex items-center justify-center gap-2 text-red-400">
              <AlertCircle className="w-5 h-5 shrink-0" aria-hidden="true" />
              <h3 className="heading-xs font-semibold text-red-400">
                {this.props.title || 'Component Rendering Error'}
              </h3>
            </div>
            <p className="body-xs text-content-secondary max-w-md mx-auto">
              {this.props.fallbackMessage ||
                'This section encountered an unexpected error and could not be displayed. Your session and data remain safe.'}
            </p>
            <div className="flex items-center justify-center gap-2 pt-1">
              <button
                type="button"
                onClick={this.handleReset}
                data-testid="error-boundary-retry"
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl border border-surface-border bg-surface-elevated text-content-primary body-xs font-semibold hover:bg-surface-card transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
              >
                <RefreshCw className="w-3.5 h-3.5 text-brand-400" aria-hidden="true" />
                <span>Try Again</span>
              </button>
              {isRoot && (
                <button
                  type="button"
                  onClick={this.handleReload}
                  data-testid="error-boundary-reload"
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl border border-surface-border bg-surface-card text-content-secondary body-xs font-semibold hover:text-content-primary hover:bg-surface-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-400"
                >
                  <span>Reload Page</span>
                </button>
              )}
            </div>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
