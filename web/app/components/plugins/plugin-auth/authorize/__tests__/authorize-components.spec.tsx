import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { AuthCategory } from '../../types'
import AddOAuthButton from '../add-oauth-button'

const commands = vi.hoisted(() => ({
  saveOAuth: vi.fn(),
  authorize: vi.fn(),
}))
vi.mock('../../hooks/use-credential', () => ({
  useGetPluginOAuthUrlHook: () => ({ mutateAsync: commands.authorize, isPending: false }),
  useSetPluginOAuthCustomClientHook: () => ({ mutateAsync: commands.saveOAuth }),
  useDeletePluginOAuthCustomClientHook: () => ({ mutateAsync: vi.fn() }),
}))
const payload = { category: AuthCategory.tool, provider: 'test-provider' }
beforeEach(() => {
  commands.saveOAuth.mockResolvedValue({})
})

it('opens settings for an unconfigured OAuth provider and saves the entered client', async () => {
  const user = userEvent.setup()
  render(
    <AddOAuthButton
      pluginPayload={payload}
      oAuthData={{
        schema: [
          {
            name: 'client_id',
            label: { en_US: 'Client ID', zh_Hans: '客户端 ID' },
            type: FormTypeEnum.textInput,
            required: true,
          },
        ],
      }}
    />,
  )
  await user.click(screen.getByRole('button', { name: /plugin.auth.common.configureClient/ }))
  await user.type(await screen.findByRole('textbox', { name: /Client ID/ }), 'client-123')
  await user.click(screen.getByRole('button', { name: 'plugin.auth.saveOnly' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(commands.saveOAuth).toHaveBeenCalledWith({
    client_params: { client_id: 'client-123' },
    enable_oauth_custom_client: true,
  })
  expect(commands.authorize).not.toHaveBeenCalled()
})
