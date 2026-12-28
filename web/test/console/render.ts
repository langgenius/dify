import type { GetAccountProfileResponse } from '@dify/contracts/api/console/account/types.gen'
import type { GetSystemFeaturesResponse } from '@dify/contracts/api/console/system-features/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type {
  RenderHookOptions,
  RenderHookResult,
  RenderOptions,
  RenderResult,
} from '@testing-library/react'
import type { ReactElement, ReactNode } from 'react'
import type { ConsoleQueryTestOptions } from './query-data'
import type { UserProfileWithMeta } from '@/features/account-profile/client'
import {
  render as testingLibraryRender,
  renderHook as testingLibraryRenderHook,
} from '@testing-library/react'
import { createStore, Provider } from 'jotai'
import { createElement, Fragment } from 'react'
import { createAccountProfileQueryWrapper } from './account-profile'
import { createConsoleQueryWrapper } from './query-data'
import { seedRegisteredConsoleStateFixture } from './state-fixture'

const createConsoleStateWrapper = (
  store: ReturnType<typeof createStore>,
  Wrapper?: React.JSXElementConstructor<{ children: ReactNode }>,
) => {
  return function ConsoleStateWrapper({ children }: { children: ReactNode }) {
    const content = Wrapper ? createElement(Wrapper, undefined, children) : children
    return createElement(Provider, { store }, content)
  }
}

export const render = (ui: ReactElement, options: RenderOptions = {}): RenderResult => {
  const store = createStore()
  const hasConsoleStateFixture = seedRegisteredConsoleStateFixture(store)
  if (!hasConsoleStateFixture) return testingLibraryRender(ui, options)

  const { wrapper, ...renderOptions } = options
  const rendered = testingLibraryRender(ui, {
    ...renderOptions,
    wrapper: createConsoleStateWrapper(store, wrapper),
  })
  const rerender = rendered.rerender

  return {
    ...rendered,
    rerender: (nextUi) => {
      seedRegisteredConsoleStateFixture(store)
      rerender(nextUi)
    },
  }
}

export const renderHook = <Result, Props = void>(
  callback: (props: Props) => Result,
  options: RenderHookOptions<Props> = {},
): RenderHookResult<Result, Props> => {
  const store = createStore()
  const hasConsoleStateFixture = seedRegisteredConsoleStateFixture(store)
  if (!hasConsoleStateFixture) return testingLibraryRenderHook(callback, options)

  const { wrapper, ...renderOptions } = options
  const rendered = testingLibraryRenderHook(callback, {
    ...renderOptions,
    wrapper: createConsoleStateWrapper(store, wrapper),
  })
  const rerender = rendered.rerender

  return {
    ...rendered,
    rerender: (props) => {
      seedRegisteredConsoleStateFixture(store)
      rerender(props)
    },
  }
}

export const renderWithAccountProfile = (
  ui: ReactElement,
  options: Omit<RenderOptions, 'wrapper'> & {
    accountProfile?: Partial<GetAccountProfileResponse>
    accountProfileMeta?: Partial<UserProfileWithMeta['meta']>
  } = {},
) => {
  const { accountProfile, accountProfileMeta, ...renderOptions } = options
  return testingLibraryRender(ui, {
    ...renderOptions,
    wrapper: createAccountProfileQueryWrapper(accountProfile, accountProfileMeta),
  })
}

export const renderWithConsoleQuery = (
  ui: ReactElement,
  options: ConsoleQueryTestOptions & Omit<RenderOptions, 'wrapper'> = {},
): RenderResult & {
  queryClient: QueryClient
  systemFeatures: GetSystemFeaturesResponse | null
} => {
  const {
    systemFeatures: sf,
    knowledgeFsFeatures,
    accountProfile,
    accountProfileMeta,
    features,
    educationStatus,
    currentWorkspace,
    trialModels,
    workspacePermissionKeys,
    pluginPolicy,
    appDslVersion,
    queryClient: qc,
    ...renderOptions
  } = options
  const { wrapper, queryClient, systemFeatures } = createConsoleQueryWrapper({
    systemFeatures: sf,
    knowledgeFsFeatures,
    accountProfile,
    accountProfileMeta,
    features,
    educationStatus,
    currentWorkspace,
    trialModels,
    workspacePermissionKeys,
    pluginPolicy,
    appDslVersion,
    queryClient: qc,
  })
  const rendered = testingLibraryRender(ui, { wrapper, ...renderOptions })
  return { ...rendered, queryClient, systemFeatures }
}

export const renderHookWithConsoleQuery = <Result, Props = void>(
  callback: (props: Props) => Result,
  /** `wrapper` renders inside the console providers, such as a `NavigationProvider`. */
  options: ConsoleQueryTestOptions & RenderHookOptions<Props> = {},
): RenderHookResult<Result, Props> & {
  queryClient: QueryClient
  systemFeatures: GetSystemFeaturesResponse | null
} => {
  const {
    systemFeatures: sf,
    knowledgeFsFeatures,
    accountProfile,
    accountProfileMeta,
    features,
    educationStatus,
    currentWorkspace,
    trialModels,
    workspacePermissionKeys,
    pluginPolicy,
    appDslVersion,
    queryClient: qc,
    wrapper: InnerWrapper = Fragment,
    ...hookOptions
  } = options
  const {
    wrapper: ConsoleWrapper,
    queryClient,
    systemFeatures,
  } = createConsoleQueryWrapper({
    systemFeatures: sf,
    knowledgeFsFeatures,
    accountProfile,
    accountProfileMeta,
    features,
    educationStatus,
    currentWorkspace,
    trialModels,
    workspacePermissionKeys,
    pluginPolicy,
    appDslVersion,
    queryClient: qc,
  })
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(ConsoleWrapper, null, createElement(InnerWrapper, null, children))
  const rendered = testingLibraryRenderHook(callback, { wrapper, ...hookOptions })
  return { ...rendered, queryClient, systemFeatures }
}
