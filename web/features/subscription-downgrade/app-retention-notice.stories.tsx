import type { Meta, StoryObj } from '@storybook/nextjs-vite'
import { expect, fn } from 'storybook/test'
import { AppRetentionNotice } from './app-retention-notice'

const meta = {
  title: 'Features/Subscription Downgrade/App Retention Notice',
  component: AppRetentionNotice,
  args: {
    title: 'Your paid plan ended on November 26',
    description:
      'Your 5 most recently used apps stay active. You can change this selection once by December 2.',
    actionLabel: 'Choose apps to keep',
    onChooseApps: fn(),
  },
} satisfies Meta<typeof AppRetentionNotice>

export default meta
type Story = StoryObj<typeof meta>

export const Home: Story = {
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole('button', { name: 'Choose apps to keep' }))
    await expect(args.onChooseApps).toHaveBeenCalledOnce()
  },
}

export const Studio: Story = {
  args: {
    description:
      'Your 5 most recently used apps (including agents) stay active. You can change this selection once by December 2.',
  },
}
