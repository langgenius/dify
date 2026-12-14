import type { TagResponse } from '@dify/contracts/api/console/tags/types.gen'
import type { i18n } from 'i18next'
import type { ReactElement } from 'react'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createConsoleQueryWrapper } from './console/query-data'
import { seedTags } from './console/tags'

export async function renderWithTags(
  ui: ReactElement,
  tags: TagResponse[] | undefined,
  workspacePermissionKeys = ['app.tag.manage', 'dataset.tag.manage', 'snippets.create_and_modify'],
  i18nInstance?: i18n,
) {
  const { wrapper: Wrapper, queryClient } = createConsoleQueryWrapper({ workspacePermissionKeys })
  if (tags) seedTags(queryClient, tags)
  const content = (
    <>
      {ui}
      <AppToaster />
    </>
  )
  return {
    ...(await render(
      <Wrapper>
        {i18nInstance ? <I18nextProvider i18n={i18nInstance}>{content}</I18nextProvider> : content}
      </Wrapper>,
    )),
    queryClient,
  }
}
