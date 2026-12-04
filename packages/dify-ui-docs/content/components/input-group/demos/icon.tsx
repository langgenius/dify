import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import * as React from 'react'

const knowledgeBases = [
  { name: 'Product FAQ', docs: '24 docs' },
  { name: 'Refund policy', docs: '12 docs' },
  { name: 'API reference', docs: '48 docs' },
  { name: 'Release notes', docs: '19 docs' },
] as const

export function InputGroupIconDemo() {
  const [query, setQuery] = React.useState('')
  const normalized = query.trim().toLowerCase()
  const filtered = normalized
    ? knowledgeBases.filter((item) => item.name.toLowerCase().includes(normalized))
    : knowledgeBases

  return (
    <div className="flex w-full max-w-80 flex-col gap-3">
      <search>
        <InputGroup>
          <InputGroupInput
            type="search"
            aria-label="Search knowledge bases"
            placeholder="Search knowledge bases…"
            value={query}
            onValueChange={setQuery}
            autoCapitalize="none"
            autoComplete="off"
            autoCorrect="off"
            spellCheck={false}
            enterKeyHint="search"
          />
          <InputGroupAddon>
            <span
              aria-hidden="true"
              className="i-ri-search-line size-4 text-components-input-text-placeholder"
            />
          </InputGroupAddon>
        </InputGroup>
      </search>
      {filtered.length > 0 ? (
        <ul className="divide-y divide-divider-subtle">
          {filtered.map((item) => (
            <li key={item.name} className="flex items-center justify-between gap-3 py-2">
              <span className="min-w-0 truncate system-sm-medium text-text-primary">
                {item.name}
              </span>
              <span className="shrink-0 system-xs-regular text-text-tertiary tabular-nums">
                {item.docs}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="py-3 text-center system-xs-regular text-text-tertiary">
          No matching knowledge bases.
        </p>
      )}
    </div>
  )
}
