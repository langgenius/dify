import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { asMarkdown } from 'fumadocs-core/server'

const keySymbols: Record<string, { symbol: string; label: string }> = {
  ArrowUp: { symbol: '↑', label: 'Up arrow' },
  ArrowDown: { symbol: '↓', label: 'Down arrow' },
  ArrowLeft: { symbol: '←', label: 'Left arrow' },
  ArrowRight: { symbol: '→', label: 'Right arrow' },
  '↑': { symbol: '↑', label: 'Up arrow' },
  '↓': { symbol: '↓', label: 'Down arrow' },
  '←': { symbol: '←', label: 'Left arrow' },
  '→': { symbol: '→', label: 'Right arrow' },
  '↵': { symbol: '↵', label: 'Enter' },
  '⌘': { symbol: '⌘', label: 'Command' },
  Esc: { symbol: 'Esc', label: 'Escape' },
}

function Key({ name }: { name: string }) {
  const known = keySymbols[name]
  if (known)
    return (
      <Kbd>
        <span aria-hidden="true">{known.symbol}</span>
        <span className="sr-only">{known.label}</span>
      </Kbd>
    )
  return <Kbd>{name}</Kbd>
}

function KeyboardKeys({ combos }: { combos: string[][] }) {
  if (asMarkdown())
    return combos.map((combo) => combo.map((key) => `\`${key}\``).join(' + ')).join(', ')
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1.5 gap-y-1">
      {combos.map((combo, index) => (
        <span key={combo.join('+')} className="inline-flex items-center gap-1.5">
          {index > 0 && <span className="text-text-tertiary">or</span>}
          <KbdGroup>
            {combo.map((key, keyIndex) => (
              <span key={key} className="inline-flex items-center gap-0.5">
                {keyIndex > 0 && <span className="text-text-tertiary">+</span>}
                <Key name={key} />
              </span>
            ))}
          </KbdGroup>
        </span>
      ))}
    </span>
  )
}

export { KeyboardKeys }
