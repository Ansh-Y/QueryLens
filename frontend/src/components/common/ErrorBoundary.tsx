import { Component, type ErrorInfo, type ReactNode } from "react";
import { captureClientError } from "../../utils/telemetry";

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
  errorMessage: string | null;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  public state: ErrorBoundaryState = {
    hasError: false,
    errorMessage: null,
  };

  public static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      errorMessage: error.message || "Unexpected rendering failure",
    };
  }

  public componentDidCatch(error: Error, errorInfo: ErrorInfo): void {
    captureClientError(error, errorInfo.componentStack ?? undefined);
  }

  private handleReset = () => {
    this.setState({ hasError: false, errorMessage: null });
  };

  public render(): ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div
        role="alert"
        className="flex min-h-screen items-center justify-center bg-[#090d16] p-6 text-slate-100"
      >
        <div className="w-full max-w-md rounded-xl border border-rose-500/30 bg-slate-900/90 p-6 shadow-2xl">
          <p className="text-xs font-semibold uppercase tracking-wider text-rose-400">
            Application Error
          </p>
          <h1 className="mt-2 text-lg font-semibold text-white">
            Something went wrong while rendering QueryLens
          </h1>
          <p className="mt-2 text-sm text-slate-300">
            The interface encountered an unexpected client error. Your saved queries and analysis
            history remain unaffected.
          </p>
          {this.state.errorMessage && (
            <pre className="mt-4 overflow-x-auto rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs text-rose-300">
              {this.state.errorMessage}
            </pre>
          )}
          <div className="mt-5 flex gap-3">
            <button
              type="button"
              onClick={this.handleReset}
              className="rounded-lg bg-cyan-500 px-4 py-2 text-sm font-medium text-slate-950 hover:bg-cyan-400"
            >
              Try Again
            </button>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-slate-700"
            >
              Reload Page
            </button>
          </div>
        </div>
      </div>
    );
  }
}
