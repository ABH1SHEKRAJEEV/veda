/**
 * Application error boundary (Prompt 8 §8).
 *
 * An unexpected render failure must not take the whole application down and
 * must not be hidden: the boundary shows an explicit, non-diagnostic fallback
 * (no stack trace, no internal paths reach the clinician) and offers a reset.
 * Detailed information is logged to the console only.
 *
 * Note: this catches *render* failures. API failures never reach it — the API
 * client converts every request outcome into a typed `ApiResult`, so a failed
 * call is a state, not a thrown exception.
 */
import { Component } from 'react'
import type { ErrorInfo, ReactNode } from 'react'

interface ErrorBoundaryProps {
  readonly children: ReactNode
  /** Optional custom fallback. Receives a callback that clears the error. */
  readonly renderFallback?: (error: Error, reset: () => void) => ReactNode
}

interface ErrorBoundaryState {
  readonly error: Error | null
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  override state: ErrorBoundaryState = { error: null }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error }
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    // Server-side logging does not exist for the SPA; the console is the only
    // non-clinical channel. The message shown to the user stays generic.
    console.error('VEDA frontend render error', error, info.componentStack)
  }

  private readonly reset = (): void => {
    this.setState({ error: null })
  }

  override render(): ReactNode {
    const { error } = this.state
    if (!error) return this.props.children

    if (this.props.renderFallback) {
      return this.props.renderFallback(error, this.reset)
    }

    return (
      <div className="panel panel--error" role="alert">
        <h2>Something went wrong displaying this result</h2>
        <p>
          The interface failed to render. No clinical result is shown, and none should be inferred
          from this screen. Reload or retry, and report this if it persists.
        </p>
        <button type="button" onClick={this.reset}>
          Retry display
        </button>
      </div>
    )
  }
}
