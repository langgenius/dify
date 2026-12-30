import type { Locator } from 'vite-plus/test/browser'
import { page } from 'vite-plus/test/browser'
import {
  createExternalOperation,
  createExternalVerification,
} from '@/features/agent-v2/roster/__tests__/external-connection-fixture'

export function externalAgentConnection(agentId: string) {
  return {
    verify: { post: () => createExternalVerification() },
    post: () => createExternalOperation({ resource_id: agentId }),
  }
}

export async function connectExternalAgent(picker: Locator) {
  await picker.getByRole('button', { name: 'Connect external agent', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Connect external agent', exact: true })
  await dialog
    .getByRole('textbox', { name: 'A2A endpoint', exact: true })
    .fill('https://agents.example.test/contract')
  await dialog.getByRole('button', { name: 'Verify connection', exact: true }).click()
  await expect
    .element(dialog.getByRole('textbox', { name: 'Description', exact: true }))
    .toHaveValue('Reviews contracts.')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.element(dialog).not.toBeInTheDocument()
}
