import type { ContactOption } from '@dify/contracts/api/console/workspaces/types.gen'
import { createPreviewCardHandle, PreviewCardTrigger } from '@langgenius/dify-ui/preview-card'
import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { RecipientContactPreview } from '../components/recipient-contact-preview'
import { contact } from './fixtures/contact-api'

function Harness({ target }: { target: ContactOption }) {
  const [handle] = useState(() => createPreviewCardHandle<ContactOption>())
  return (
    <>
      <PreviewCardTrigger handle={handle} payload={target} href="#contact">
        Contact
      </PreviewCardTrigger>
      <RecipientContactPreview handle={handle} getSourceLabel={() => 'Workspace'} />
    </>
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
    await page.getByRole('link', { name: 'Contact' }).hover()
    await expect.element(page.getByText(contact.name)).toBeVisible()
    const channels = page.getByRole('group', { name: 'contacts.details.channels' })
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
    await page.getByRole('link', { name: 'Contact' }).hover()
    await expect.element(page.getByText(contact.name)).toBeVisible()
    await expect.element(page.getByRole('img', { name: 'Feishu' })).toBeVisible()
    await expect
      .element(page.getByRole('img', { name: 'contacts.directory.channel.email' }))
      .not.toBeInTheDocument()
  })

  it('does not imply an IM binding for an email-only contact', async () => {
    await render(<Harness target={contact} />)
    await page.getByRole('link', { name: 'Contact' }).hover()
    await expect.element(page.getByText(contact.name)).toBeVisible()
    await expect
      .element(page.getByRole('img', { name: 'contacts.directory.channel.email' }))
      .toBeVisible()
    expect(page.getByRole('img').all()).toHaveLength(1)
    await expect.element(page.getByRole('img', { name: 'Feishu' })).not.toBeInTheDocument()
  })

  it('does not display a channel when no email or IM provider is available', async () => {
    await render(<Harness target={{ ...contact, email: null }} />)
    await page.getByRole('link', { name: 'Contact' }).hover()
    await expect.element(page.getByText(contact.name)).toBeVisible()
    await expect
      .element(page.getByRole('group', { name: 'contacts.details.channels' }))
      .not.toBeInTheDocument()
    await expect.element(page.getByRole('img')).not.toBeInTheDocument()
  })
})
