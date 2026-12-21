import type { ContactOption } from '@dify/contracts/api/console/workspaces/types.gen'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { RecipientContactPreview } from '../components/recipient-contact-preview'
import { contact } from './fixtures/contact-api'

function Harness({ target }: { target: ContactOption }) {
  return (
    <RecipientContactPreview
      contact={target}
      sourceLabel="Workspace"
      triggerLabel="Contact details"
    />
  )
}

beforeEach(async () => {
  onTestFinished(guardUnexpectedFetch())
  await page.viewport(1000, 700)
})

describe('recipient contact preview', () => {
  it('shows each bound IM provider once alongside Email with an accessible channel name', async () => {
    await render(
      <Harness
        target={{
          ...contact,
          im_providers: ['feishu', 'lark', 'slack', 'ding_talk', 'ms_teams', 'we_com', 'feishu'],
        }}
      />,
    )
    await page.getByRole('button', { name: 'Contact details' }).click()
    const dialog = page.getByRole('dialog', { name: contact.name })
    const channels = dialog.getByRole('group', { name: 'contacts.details.channels' })
    for (const name of [
      'contacts.directory.channel.email',
      'Feishu',
      'Lark',
      'Slack',
      'DingTalk',
      'Microsoft Teams',
      'WeCom',
    ]) {
      await expect.element(channels.getByRole('img', { name })).toBeVisible()
    }
    expect(channels.getByRole('img').all()).toHaveLength(7)
  })

  it('shows a bound IM channel even when the contact has no email', async () => {
    await render(<Harness target={{ ...contact, email: null, im_providers: ['feishu'] }} />)
    await page.getByRole('button', { name: 'Contact details' }).click()
    const dialog = page.getByRole('dialog', { name: contact.name })
    await expect.element(dialog.getByRole('img', { name: 'Feishu' })).toBeVisible()
    await expect
      .element(dialog.getByRole('img', { name: 'contacts.directory.channel.email' }))
      .not.toBeInTheDocument()
  })

  it('does not imply an IM binding for an email-only contact', async () => {
    await render(<Harness target={contact} />)
    await page.getByRole('button', { name: 'Contact details' }).click()
    const dialog = page.getByRole('dialog', { name: contact.name })
    await expect
      .element(dialog.getByRole('img', { name: 'contacts.directory.channel.email' }))
      .toBeVisible()
    expect(dialog.getByRole('img').all()).toHaveLength(1)
    await expect.element(dialog.getByRole('img', { name: 'Feishu' })).not.toBeInTheDocument()
  })

  it('does not display a channel when no email or IM provider is available', async () => {
    await render(<Harness target={{ ...contact, email: null }} />)
    await page.getByRole('button', { name: 'Contact details' }).click()
    const dialog = page.getByRole('dialog', { name: contact.name })
    await expect
      .element(dialog.getByRole('group', { name: 'contacts.details.channels' }))
      .not.toBeInTheDocument()
    await expect.element(dialog.getByRole('img')).not.toBeInTheDocument()
  })
})
