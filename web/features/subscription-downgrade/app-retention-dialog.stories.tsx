import type { Meta, StoryObj } from '@storybook/nextjs-vite'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useState } from 'react'
import { expect, fn, screen, within } from 'storybook/test'
import { SearchInput } from '@/app/components/base/search-input'
import { AppRetentionDialog } from './app-retention-dialog'
import { AppRetentionNotice } from './app-retention-notice'

const draftApps = [
  {
    name: 'Python bug fixer',
    type: 'Chatbot',
    icon: '🐍',
    bg: '#ECFDF3',
    tag: 'Utilities',
    creator: 'Evan',
  },
  {
    name: 'Book Translation',
    type: 'Workflow',
    icon: '📙',
    bg: '#FFF6ED',
    tag: 'Utilities',
    creator: 'Evan',
  },
  {
    name: 'Dify Feature Request Copilot',
    type: 'Chatbot',
    icon: '🤖',
    bg: '#EFF8FF',
    tag: 'Productivity',
    creator: 'Evan',
  },
  {
    name: 'YouTube Channel Data Analysis',
    type: 'Chatflow',
    icon: '📺',
    bg: '#F5F5F5',
    tag: 'Productivity',
    creator: 'Evan',
  },
  {
    name: 'Three-Step Translation Workflow',
    type: 'Workflow',
    icon: '🍯',
    bg: '#FFF6ED',
    tag: 'Utilities',
    creator: 'Evan',
  },
  {
    name: 'SVG Logo Design',
    type: 'Agent',
    icon: '🪄',
    bg: '#EFF8FF',
    tag: 'Utilities',
    creator: 'Ann',
  },
  {
    name: 'Travel Consultant',
    type: 'Chatbot',
    icon: '🌴',
    bg: '#ECFDF3',
    tag: 'Productivity',
    creator: 'Ann',
  },
].map(({ icon, bg, ...app }) => ({
  ...app,
  id: app.name,
  icon: { icon, icon_background: bg, icon_type: 'emoji' as const },
}))

type FilterProps = {
  label: string
  value: string | null
  values: string[]
  onChange: (value: string | null) => void
  showLabelPrefix?: boolean
}

function Filter({ label, value, values, onChange, showLabelPrefix }: FilterProps) {
  return (
    <Select<string>
      items={values.map((option) => ({ value: option, label: option }))}
      value={value}
      onValueChange={onChange}
    >
      <SelectTrigger className="w-auto" aria-label={label}>
        {showLabelPrefix && (
          <span aria-hidden className="text-text-tertiary">
            {label}{' '}
          </span>
        )}
        <SelectValue placeholder={label} />
      </SelectTrigger>
      <SelectContent>
        {values.map((option) => (
          <SelectItem<string> key={option} value={option}>
            <SelectItemText>{option}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

function Preview({ onConfirm }: { onConfirm: (ids: string[]) => void }) {
  const [open, setOpen] = useState(true)
  const [keyword, setKeyword] = useState('')
  const [type, setType] = useState<string | null>(null)
  const [tag, setTag] = useState<string | null>(null)
  const [creator, setCreator] = useState<string | null>(null)
  const [sort, setSort] = useState<string | null>('Last used')
  const candidates = draftApps.filter(
    (app) =>
      app.name.toLowerCase().includes(keyword.trim().toLowerCase()) &&
      (!type || type === 'All types' || app.type === type) &&
      (!tag || tag === 'All tags' || app.tag === tag) &&
      (!creator || creator === 'All creators' || app.creator === creator),
  )
  if (sort === 'Name') candidates.sort((left, right) => left.name.localeCompare(right.name))

  return (
    <>
      <AppRetentionNotice
        title="Your paid plan ended on November 26"
        description="Your 5 most recently used apps stay active. You can change this selection once by December 2."
        actionLabel="Choose apps to keep"
        onChooseApps={() => setOpen(true)}
      />
      <AppRetentionDialog
        open={open}
        onOpenChange={setOpen}
        onConfirm={(ids) => {
          onConfirm(ids)
          setOpen(false)
        }}
        candidates={candidates}
        defaultSelectedIds={draftApps.slice(0, 5).map((app) => app.id)}
        limit={5}
        filters={
          <>
            <Filter
              label="Types"
              value={type}
              values={['All types', 'Chatbot', 'Workflow', 'Chatflow', 'Agent']}
              onChange={setType}
            />
            <Filter
              label="Tags"
              value={tag}
              values={['All tags', 'Utilities', 'Productivity']}
              onChange={setTag}
            />
            <Filter
              label="Creators"
              value={creator}
              values={['All creators', 'Evan', 'Ann']}
              onChange={setCreator}
            />
            <Filter
              label="Sort by"
              showLabelPrefix
              value={sort}
              values={['Last used', 'Name']}
              onChange={setSort}
            />
            <SearchInput
              value={keyword}
              onValueChange={setKeyword}
              placeholder="Search apps"
              aria-label="Search apps"
              className="min-w-32 flex-1"
            />
          </>
        }
        labels={{
          title: 'Choose apps to keep',
          description: 'Your workspace can keep up to 5 active apps, including agents.',
          warning: 'You can confirm your selection only once',
          deadline:
            'If you don’t confirm by December 2, your 5 most recently used apps will stay active. All other apps will be disabled.',
          close: 'Close',
          confirm: 'Confirm selection',
          count: (count) => `Apps (${count})`,
          selection: (count, limit) => `${count} of ${limit} selected`,
        }}
      />
    </>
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
