import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

const apps = [
  { name: 'Customer support bot', mode: 'Chatflow' },
  { name: 'Release notes writer', mode: 'Workflow' },
  { name: 'Contract reviewer', mode: 'Workflow' },
  { name: 'SQL query assistant', mode: 'Agent' },
] as const

export function InputToolbarSearchDemo() {
  const [query, setQuery] = React.useState('')
  const normalized = query.trim().toLowerCase()
  const filtered = normalized
    ? apps.filter(
        (app) =>
          app.name.toLowerCase().includes(normalized) ||
          app.mode.toLowerCase().includes(normalized),
      )
    : apps

  return (
    <div className="flex w-full max-w-sm flex-col gap-3">
      <div className="flex items-center justify-between gap-3">
        <p className="shrink-0 system-md-semibold text-text-primary">Apps</p>
        <search className="w-full max-w-48">
          <Input
            type="search"
            aria-label="Search apps"
            placeholder="e.g. Agent"
            value={query}
            onValueChange={setQuery}
            autoCapitalize="none"
            autoComplete="off"
            autoCorrect="off"
            enterKeyHint="search"
            spellCheck={false}
          />
        </search>
      </div>
      {filtered.length > 0 ? (
        <ul className="divide-y divide-divider-subtle">
          {filtered.map((app) => (
            <li key={app.name} className="flex items-center justify-between gap-3 py-2">
              <span className="min-w-0 truncate system-sm-medium text-text-primary">
                {app.name}
              </span>
              <span className="shrink-0 system-xs-regular text-text-tertiary">{app.mode}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="py-3 text-center system-xs-regular text-text-tertiary">No matching apps.</p>
      )}
    </div>
  )
}
