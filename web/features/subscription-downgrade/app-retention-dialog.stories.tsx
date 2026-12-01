import type { Meta, StoryObj } from '@storybook/nextjs-vite'
import type { ComponentProps } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useState } from 'react'
import { expect, fn, screen, within } from 'storybook/test'
import { AppRetentionDialogContent } from './app-retention-dialog'
import { AppRetentionNotice } from './app-retention-notice'

const draftApps = [
  {
    name: 'Python bug fixer',
    mode: 'chat',
    icon: '🐍',
    bg: '#ECFDF3',
    tag: 'Utilities',
    creator: 'Evan',
  },
  {
    name: 'Book Translation',
    mode: 'workflow',
    icon: '📙',
    bg: '#FFF6ED',
    tag: 'Utilities',
    creator: 'Evan',
  },
  {
    name: 'Dify Feature Request Copilot',
    mode: 'chat',
    icon: '🤖',
    bg: '#EFF8FF',
    tag: 'Productivity',
    creator: 'Evan',
  },
  {
    name: 'YouTube Channel Data Analysis',
    mode: 'advanced-chat',
    icon: '📺',
    bg: '#F5F5F5',
    tag: 'Productivity',
    creator: 'Evan',
  },
  {
    name: 'Three-Step Translation Workflow',
    mode: 'workflow',
    icon: '🍯',
    bg: '#FFF6ED',
    tag: 'Utilities',
    creator: 'Evan',
  },
  {
    name: 'SVG Logo Design',
    mode: 'agent-chat',
    icon: '🪄',
    bg: '#EFF8FF',
    tag: 'Utilities',
    creator: 'Ann',
  },
  {
    name: 'Travel Consultant',
    mode: 'chat',
    icon: '🌴',
    bg: '#ECFDF3',
    tag: 'Productivity',
    creator: 'Ann',
  },
] as const

const candidates: ComponentProps<typeof AppRetentionDialogContent>['candidates'] = draftApps.map(
  ({ icon, bg, tag, creator, ...app }) => ({
    ...app,
    id: app.name,
    icon: { icon, icon_background: bg, icon_type: 'emoji' as const },
    tags: [{ id: tag, name: tag }],
    creatorName: creator,
  }),
)

function Preview({ onConfirm }: { onConfirm: (ids: string[]) => void }) {
  const [open, setOpen] = useState(true)

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <AppRetentionNotice
        title="Your paid plan ended on November 26"
        description="Your 5 most recently used apps stay active. You can change this selection once by December 2."
        action={
          <DialogTrigger render={<Button variant="secondary" size="medium" />}>
            Choose apps to keep
          </DialogTrigger>
        }
      />
      <AppRetentionDialogContent
        onConfirm={(ids) => {
          onConfirm(ids)
          setOpen(false)
        }}
        candidates={candidates}
        defaultSelectedIds={candidates.slice(0, 5).map((app) => app.id)}
        limit={5}
        labels={{
          title: 'Choose apps to keep',
          description: 'Your workspace can keep up to 5 active apps (including agents).',
          warning: 'You can confirm your selection only once',
          deadline:
            'If you don’t confirm by December 2, your 5 most recently used apps (including agents) will stay active. All other apps will be disabled.',
          close: 'Close',
          confirm: 'Confirm selection',
          count: (count) => `Apps (${count})`,
          selection: (count, limit) => `${count} of ${limit} selected`,
        }}
      />
    </Dialog>
  )
}

const meta = {
  title: 'Features/Subscription Downgrade/App Retention Dialog',
  component: Preview,
  args: { onConfirm: fn() },
} satisfies Meta<typeof Preview>

export default meta
type Story = StoryObj<typeof meta>

export const Default: Story = {}

export const ChangeSelection: Story = {
  play: async ({ args, userEvent }) => {
    const dialog = within(await screen.findByRole('dialog', { name: 'Choose apps to keep' }))
    const newSelection = dialog.getByRole('checkbox', { name: /SVG Logo Design/ })
    await expect(newSelection).toBeDisabled()
    await userEvent.click(dialog.getByRole('checkbox', { name: /Python bug fixer/ }))
    await userEvent.type(dialog.getByRole('searchbox', { name: 'Search apps' }), 'SVG')
    await userEvent.click(newSelection)
    await userEvent.click(dialog.getByRole('button', { name: 'Confirm selection' }))
    await expect(args.onConfirm).toHaveBeenCalledWith([
      'Book Translation',
      'Dify Feature Request Copilot',
      'YouTube Channel Data Analysis',
      'Three-Step Translation Workflow',
      'SVG Logo Design',
    ])
  },
}
