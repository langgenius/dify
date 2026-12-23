import type { ComponentType, ReactNode } from 'react'
import { createElement, lazy, Suspense } from 'react'

type DynamicOptionsLoadingProps = {
  error?: Error | null
  isLoading?: boolean
  pastDelay?: boolean
  retry?: () => void
  timedOut?: boolean
}

// eslint-disable-next-line ts/no-empty-object-type -- Match Next dynamic default generic props `{}` for broad component compatibility.
type DynamicOptions<_P = {}> = {
  loading?: (loadingProps: DynamicOptionsLoadingProps) => ReactNode
  ssr?: boolean
} & Record<string, unknown>

type LoaderComponent<P> = ComponentType<P> | { default: ComponentType<P> }
// eslint-disable-next-line ts/no-empty-object-type
type Loader<P = {}> = () => Promise<LoaderComponent<P>>

function resolveLoadedComponent<P>(loaded: LoaderComponent<P>): { default: ComponentType<P> } {
  if (typeof loaded === 'object' && loaded !== null && 'default' in loaded) {
    return { default: loaded.default }
  }
  return { default: loaded }
}

// eslint-disable-next-line ts/no-empty-object-type
export default function dynamic<P = {}>(
  loader: Loader<P>,
  options?: DynamicOptions<P>,
): ComponentType<P> {
  const LazyComponent = lazy(async () => resolveLoadedComponent(await loader()))
  const LoadingComponent = options?.loading

  function DynamicComponent(props: P) {
    const fallback = LoadingComponent ? createElement(LoadingComponent, { isLoading: true }) : null
    return (
      <Suspense fallback={fallback}>
        {/* eslint-disable-next-line ts/no-explicit-any -- React.lazy ExoticComponent props forwarding */}
        <LazyComponent {...(props as any)} />
      </Suspense>
    )
  }

  DynamicComponent.displayName = 'DynamicComponent'
  return DynamicComponent
}
