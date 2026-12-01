import type { GetAccountProfileResponse } from '@dify/contracts/api/console/account/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { RenderOptions } from '@testing-library/react'
import type { ReactElement } from 'react'
import type { UserProfileWithMeta } from '@/features/account-profile/client'
import { render } from '@testing-library/react'
import { consoleQueryKey } from '@/test/console/operation-hooks'
import { createQueryClientWrapper } from '@/test/console/query-client'
import { createTestQueryClient } from '@/test/query-client'

type AccountProfileMeta = UserProfileWithMeta['meta']

const accountProfileQueryKey = consoleQueryKey('account.profile.get')

const createAccountProfileFixture = (
  overrides: Partial<GetAccountProfileResponse> = {},
): GetAccountProfileResponse => ({
  id: 'user-1',
  name: 'Test User',
  email: 'test@dify.ai',
  avatar: '',
  avatar_url: null,
  is_password_set: false,
  timezone: 'Asia/Shanghai',
  ...overrides,
})

const createMockUserProfileResponse = (
  profile: Partial<GetAccountProfileResponse> = {},
  meta: Partial<AccountProfileMeta> = {},
): UserProfileWithMeta => ({
  profile: createAccountProfileFixture(profile),
  meta: {
    currentVersion: null,
    currentEnv: null,
    ...meta,
  },
})

export const seedAccountProfileQuery = (
  queryClient: QueryClient,
  profile: Partial<GetAccountProfileResponse> = {},
  meta: Partial<AccountProfileMeta> = {},
) => {
  const data = createMockUserProfileResponse(profile, meta)
  queryClient.setQueryData(accountProfileQueryKey, data)
  return data
}

export const ensureAccountProfileQuery = (
  queryClient: QueryClient,
  profile: Partial<GetAccountProfileResponse> = {},
  meta: Partial<AccountProfileMeta> = {},
) => {
  // oxlint-disable-next-line dify/no-query-data-type-parameters -- consoleQueryKey builds an untagged key so partial console mocks cannot supply a DataTag
  const existingProfile = queryClient.getQueryData<UserProfileWithMeta>(accountProfileQueryKey)
  if (existingProfile === undefined) return seedAccountProfileQuery(queryClient, profile, meta)

  return existingProfile
}

export const createAccountProfileQueryClient = (
  profile: Partial<GetAccountProfileResponse> = {},
  meta: Partial<AccountProfileMeta> = {},
  options?: Parameters<typeof createTestQueryClient>[1],
) => {
  const queryClient = createTestQueryClient(undefined, options)

  seedAccountProfileQuery(queryClient, profile, meta)

  return queryClient
}

export const createAccountProfileQueryWrapper = (
  profile: Partial<GetAccountProfileResponse> = {},
  meta: Partial<AccountProfileMeta> = {},
) => {
  const queryClient = createAccountProfileQueryClient(profile, meta)
  return createQueryClientWrapper(queryClient)
}

export const renderWithAccountProfile = (
  ui: ReactElement,
  options: Omit<RenderOptions, 'wrapper'> & {
    accountProfile?: Partial<GetAccountProfileResponse>
    accountProfileMeta?: Partial<AccountProfileMeta>
  } = {},
) => {
  const { accountProfile, accountProfileMeta, ...renderOptions } = options
  return render(ui, {
    ...renderOptions,
    wrapper: createAccountProfileQueryWrapper(accountProfile, accountProfileMeta),
  })
}
