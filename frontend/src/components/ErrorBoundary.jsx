import { Component } from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';

export class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, message: '' };
  }

  static getDerivedStateFromError(error) {
    return {
      hasError: true,
      message: error?.message || 'An unexpected UI error occurred.',
    };
  }

  componentDidCatch(error, info) {
    console.error('UI ErrorBoundary caught error:', error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="app-shell-bg flex min-h-screen items-center justify-center p-6">
          <div className="glass-modal max-w-md w-full rounded-3xl p-7 text-center space-y-4">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-rose-500/16 text-rose-500 dark:text-rose-400">
              <AlertTriangle className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900 dark:text-white">Something went wrong</h1>
              <p className="mt-1.5 text-xs text-slate-500 dark:text-[#9cb2d3]">{this.state.message}</p>
            </div>
            <button
              onClick={() => window.location.reload()}
              className="nexora-btn-primary inline-flex items-center gap-2 rounded-2xl px-5 py-2.5 text-xs"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Reload Application
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
