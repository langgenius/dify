'use client'
import type { ErrorInfo, ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { RiAlertLine, RiBugLine } from '@remixicon/react'
import { QueryErrorResetBoundary, useQueryErrorResetBoundary } from '@tanstack/react-query'
import * as React from 'react'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { IS_DEV } from '@/config'

type ErrorBoundaryState = {
  hasError: boolean
  error: Error | null
  errorInfo: ErrorInfo | null
  errorCount: number
}

type ErrorBoundaryProps = {
  children: ReactNode
  fallback?: ReactNode | ((error: Error, reset: () => void) => ReactNode)
  onError?: (error: Error, errorInfo: ErrorInfo) => void
  onReset?: () => void
  showDetails?: boolean
  className?: string
  resetKeys?: Array<string | number>
  resetOnPropsChange?: boolean
  isolate?: boolean
  enableRecovery?: boolean
  customTitle?: string
  customMessage?: string
}

type ErrorBoundaryCopy = {
  componentStack: string
  details: string
  error: string
  formatErrorCount: (count: number) => string
  message: string
  reload: string
  title: string
  tryAgain: string
}

// Internal class component for error catching
class ErrorBoundaryInner extends React.Component<
  ErrorBoundaryProps & {
    copy: ErrorBoundaryCopy
    resetErrorBoundary: () => void
  },
  ErrorBoundaryState
> {
  constructor(props: ErrorBoundaryInner['props']) {
    super(props)
    this.state = {
      hasError: false,
      error: null,
      errorInfo: null,
      errorCount: 0,
    }
  }

  static getDerivedStateFromError(error: Error): Partial<ErrorBoundaryState> {
    return {
      hasError: true,
      error,
    }
  }

  override componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    if (IS_DEV) {
      console.error('ErrorBoundary caught an error:', error)
      console.error('Error Info:', errorInfo)
    }

    this.setState((prevState) => ({
      errorInfo,
      errorCount: prevState.errorCount + 1,
    }))

    if (this.props.onError) this.props.onError(error, errorInfo)
  }

  override componentDidUpdate(prevProps: ErrorBoundaryInner['props']) {
    const { resetKeys, resetOnPropsChange } = this.props
    const { hasError } = this.state

    if (!hasError) return

    const hasResetKeysChanged =
      prevProps.resetKeys !== resetKeys &&
      ((resetKeys?.length ?? 0) !== (prevProps.resetKeys?.length ?? 0) ||
        resetKeys?.some((key, idx) => !Object.is(key, prevProps.resetKeys?.[idx])))

    const hasChildrenChanged = Boolean(
      resetOnPropsChange && prevProps.children !== this.props.children,
    )

    if (hasResetKeysChanged || hasChildrenChanged) this.props.resetErrorBoundary()
  }

  override render() {
    const { hasError, error, errorInfo, errorCount } = this.state
    const {
      fallback,
      children,
      showDetails = false,
      className,
      isolate = true,
      enableRecovery = true,
      customTitle,
      customMessage,
      copy,
      resetErrorBoundary,
    } = this.props

    if (hasError && error) {
      if (fallback) {
        if (typeof fallback === 'function') return fallback(error, resetErrorBoundary)

        return fallback
      }

      return (
        <div
          className={cn(
            'flex flex-col items-center justify-center rounded-lg border border-divider-subtle p-8',
            isolate && 'min-h-50',
            className,
          )}
        >
          <div className="mb-4 flex items-center gap-2">
            <RiAlertLine className="size-8 text-text-destructive" />
            <h2 className="text-xl font-semibold text-text-primary">{customTitle || copy.title}</h2>
          </div>

          <p className="mb-6 text-center text-text-secondary">{customMessage || copy.message}</p>

          {showDetails && errorInfo && (
            <details className="mb-6 w-full max-w-2xl">
              <summary className="mb-2 cursor-pointer text-sm font-medium text-text-tertiary hover:text-text-secondary">
                <span className="inline-flex items-center gap-1">
                  <RiBugLine className="size-4" />
                  {copy.details}
                </span>
              </summary>
              <div className="rounded-lg bg-background-section p-4">
                <div className="mb-2">
                  <span className="font-mono text-xs font-semibold text-text-tertiary">
                    {copy.error}
                  </span>
                  <pre className="mt-1 overflow-auto font-mono text-xs whitespace-pre-wrap text-text-primary">
                    {error.toString()}
                  </pre>
                </div>
                {errorInfo && (
                  <div>
                    <span className="font-mono text-xs font-semibold text-text-tertiary">
                      {copy.componentStack}
                    </span>
                    <pre className="mt-1 max-h-40 overflow-auto font-mono text-xs whitespace-pre-wrap text-text-secondary">
                      {errorInfo.componentStack}
                    </pre>
                  </div>
                )}
                {errorCount > 1 && (
                  <div className="mt-2 text-xs text-text-tertiary">
                    {copy.formatErrorCount(errorCount)}
                  </div>
                )}
              </div>
            </details>
          )}

          {enableRecovery && (
            <div className="flex gap-3">
              <Button variant="primary" size="small" onClick={resetErrorBoundary}>
                {copy.tryAgain}
              </Button>
              <Button variant="secondary" size="small" onClick={() => window.location.reload()}>
                {copy.reload}
              </Button>
            </div>
          )}
        </div>
      )
    }

    return children
  }
}

// Functional boundary content wired to a local Query error reset domain
const ErrorBoundaryContent: React.FC<ErrorBoundaryProps> = (props) => {
  const { t } = useTranslation(['common'])
  const { reset: resetQueries } = useQueryErrorResetBoundary()
  const [errorBoundaryKey, setErrorBoundaryKey] = useState(0)
  const { onReset } = props
  const copy = {
    componentStack: t(($) => $['errorBoundary.componentStack'], { ns: 'common' }),
    details: t(($) => $['errorBoundary.details'], { ns: 'common' }),
    error: `${t(($) => $.error, { ns: 'common' })}:`,
    formatErrorCount: (count: number) =>
      t(($) => $['errorBoundary.errorCount'], { ns: 'common', count }),
    message: t(($) => $['errorBoundary.message'], { ns: 'common' }),
    reload: t(($) => $['errorBoundary.reloadPage'], { ns: 'common' }),
    title: t(($) => $['errorBoundary.title'], { ns: 'common' }),
    tryAgain: t(($) => $['errorBoundary.tryAgain'], { ns: 'common' }),
  }

  const resetErrorBoundary = useCallback(() => {
    resetQueries()
    setErrorBoundaryKey((prev) => prev + 1)
    onReset?.()
  }, [onReset, resetQueries])

  return (
    <ErrorBoundaryInner
      key={errorBoundaryKey}
      {...props}
      copy={copy}
      resetErrorBoundary={resetErrorBoundary}
    />
  )
}

// Main functional component wrapper with a scoped Query error reset boundary
const ErrorBoundary: React.FC<ErrorBoundaryProps> = (props) => (
  <QueryErrorResetBoundary>
    <ErrorBoundaryContent {...props} />
  </QueryErrorResetBoundary>
) // HOC for wrapping components with error boundary
export function withErrorBoundary<P extends object>(
  Component: React.ComponentType<P>,
  errorBoundaryProps?: Omit<ErrorBoundaryProps, 'children'>,
): React.ComponentType<P> {
  const WrappedComponent = (props: P) => (
    <ErrorBoundary {...errorBoundaryProps}>
      <Component {...props} />
    </ErrorBoundary>
  )

  WrappedComponent.displayName = `withErrorBoundary(${Component.displayName || Component.name || 'Component'})`

  return WrappedComponent
}
export default ErrorBoundary
