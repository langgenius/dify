import type { PersonalAccessTokenDetailResponse } from '@dify/contracts/api/console/account/types.gen'
import { page } from 'vite-plus/test/browser'
import { installFakeApi } from '@/test/fake-api'
import { renderTokenPage, token, tokenList } from './browser-test-env'

vi.unmock('react-i18next')

it.each(['Edit', 'Duplicate'])(
  'keeps the %s form and its focus in place when the saved access arrives',
  async (action) => {
    const saved = {
      ...token,
      workspace_scope_mode: 'none' as const,
      workspace_count: 0,
      resource_count: 2,
      unavailable_count: 1,
    }
    const resource = {
      resource_id: token.id,
      resource_type: 'app_deployment' as const,
      parent_app_id: null,
      display_name: 'Assistant',
      workspace_id: token.id,
      workspace_name: 'Production',
      available: true,
      reason: null,
    }
    let resolveDetail!: (detail: PersonalAccessTokenDetailResponse) => void
    const detail = new Promise<PersonalAccessTokenDetailResponse>((resolve) => {
      resolveDetail = resolve
    })
    const api = installFakeApi({
      console: {
        account: {
          personalAccessTokens: {
            get: () => tokenList([saved]),
            byTokenId: { get: () => detail },
          },
          personalAccessTokenResources: {
            get: () => ({ data: [], next_cursor: null, has_more: false }),
          },
        },
      },
    })
    onTestFinished(api)
    await page.viewport(1100, 800)
    const { screen } = await renderTokenPage()
    await screen.getByRole('button', { name: action, exact: true }).click()
    const dialog = screen.getByRole('dialog')
    const name = dialog.getByRole('textbox', { name: 'Name' })
    const close = dialog.getByRole('button', { name: 'Close', exact: true })
    await expect.element(name).toHaveValue(saved.name)
    await expect.element(name).toBeDisabled()
    await expect.element(close).toHaveFocus()
    await expect.element(dialog.getByText('Loading resources...')).toBeVisible()
    await expect.element(dialog.getByRole('status')).not.toBeInTheDocument()
    const { offsetHeight } = dialog.element() as HTMLElement

    resolveDetail({
      token: saved,
      resources: [
        resource,
        {
          ...resource,
          resource_id: '019a0000-0000-7000-8000-000000000002',
          display_name: 'Removed',
          available: false,
          reason: 'access_removed',
        },
      ],
      workspaces: [],
    })
    await expect
      .element(dialog.getByRole('checkbox', { name: 'Assistant', exact: true }))
      .toBeChecked()
    await expect.element(name).toBeEnabled()
    await expect.element(close).toHaveFocus()
    expect((dialog.element() as HTMLElement).offsetHeight).toBe(offsetHeight)
  },
)
