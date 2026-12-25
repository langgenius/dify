import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createTestNavigation } from '@/test/navigation'
import { Component as DevicePage } from '../device.route'

export async function renderDevicePage({ signedIn = false, sso = false, url = '/device' } = {}) {
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    accountProfile: signedIn
      ? { name: 'Gareth Chen', email: 'gareth@example.com', avatar_url: null }
      : null,
    currentWorkspace: { name: 'Dify Enterprise' },
    systemFeatures: {
      webapp_auth: { enabled: sso, allow_sso: sso, sso_config: { protocol: sso ? 'saml' : null } },
    },
  })
  const navigation = createTestNavigation({ url })
  const { NavigationProvider } = navigation
  const screen = await render(
    <NavigationProvider>
      <Providers>
        <DevicePage />
      </Providers>
    </NavigationProvider>,
  )
  return { screen, queryClient, navigation }
}
