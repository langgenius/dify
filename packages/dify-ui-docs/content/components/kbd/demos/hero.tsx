import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import * as React from 'react'

const shortcuts = [
  { action: 'Go to anything', keys: [{ symbol: '⌘', name: 'Command' }, { symbol: 'K' }] },
  { action: 'Save draft', keys: [{ symbol: '⌘', name: 'Command' }, { symbol: 'S' }] },
  {
    action: 'Publish app',
    keys: [{ symbol: '⌘', name: 'Command' }, { symbol: '⇧', name: 'Shift' }, { symbol: 'P' }],
  },
  { action: 'Run workflow', keys: [{ symbol: '⌥', name: 'Option' }, { symbol: 'R' }] },
]

export function KbdHeroDemo() {
  return (
    <dl className="grid w-full max-w-72 grid-cols-[1fr_auto] items-center gap-x-6 gap-y-3">
      {shortcuts.map(({ action, keys }) => (
        <div key={action} className="contents">
          <dt className="system-sm-regular text-text-secondary">{action}</dt>
          <dd className="m-0">
            <KbdGroup>
              {keys.map(({ symbol, name }) => (
                <Kbd key={symbol}>
                  {name ? (
                    <React.Fragment>
                      <span aria-hidden="true">{symbol}</span>
                      <span className="sr-only">{name}</span>
                    </React.Fragment>
                  ) : (
                    symbol
                  )}
                </Kbd>
              ))}
            </KbdGroup>
          </dd>
        </div>
      ))}
    </dl>
  )
}
