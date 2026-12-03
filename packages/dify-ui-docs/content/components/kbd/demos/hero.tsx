import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'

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
    <dl className="grid w-72 grid-cols-[1fr_auto] items-center gap-x-6 gap-y-3">
      {shortcuts.map(({ action, keys }) => (
        <div key={action} className="contents">
          <dt className="system-sm-regular text-text-secondary">{action}</dt>
          <dd className="m-0">
            <KbdGroup>
              {keys.map(({ symbol, name }) => (
                <Kbd key={symbol}>
                  {name ? (
                    <>
                      <span aria-hidden="true">{symbol}</span>
                      <span className="sr-only">{name}</span>
                    </>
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
