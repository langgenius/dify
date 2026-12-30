import type { HotkeyPlatform } from '@tanstack/react-hotkeys'
import type { WorkflowCanvasHotkeyId, WorkflowMenuHotkeyId } from '../definitions'
import type {
  PartialWorkflowShortcutHandlers,
  WorkflowShortcutHandlers,
} from '../dispatch-workflow-shortcut'
import { HotkeysProvider } from '@tanstack/react-hotkeys'
import { fireEvent, render, screen } from '@testing-library/react'
import { createPortal } from 'react-dom'
import { useWorkflowMenuKeyDown } from '../handle-workflow-menu-key-down'

function MenuShortcutHarness({
  onCopy,
  onDelete,
  onParentKeyDown,
}: {
  onCopy: () => void
  onDelete?: () => void
  onParentKeyDown?: () => void
}) {
  const handleMenuKeyDown = useWorkflowMenuKeyDown()

  return (
    <div role="presentation" onKeyDown={onParentKeyDown}>
      <div
        role="menu"
        tabIndex={0}
        onKeyDown={(event) =>
          handleMenuKeyDown(event, {
            'workflow.copy': onCopy,
            'workflow.delete': onDelete,
          })
        }
      >
        <button type="button" role="menuitem">
          Copy
        </button>
        <input aria-label="Menu search" />
        <select aria-label="Menu select">
          <option value="one">One</option>
        </select>
        <div
          role="combobox"
          aria-controls="menu-combobox-listbox"
          aria-expanded={false}
          aria-label="Menu combobox"
          tabIndex={0}
        />
        <div contentEditable suppressContentEditableWarning aria-label="Editable region">
          <span>Editable child</span>
          <div contentEditable={false}>
            <button type="button">Non-editable island</button>
          </div>
        </div>
        <button type="button" onKeyDown={(event) => event.preventDefault()}>
          Locally claimed
        </button>
        {createPortal(<button type="button">Portalled control</button>, document.body)}
      </div>
    </div>
  )
}

describe('useWorkflowMenuKeyDown', () => {
  it.each([
    {
      name: 'defaultOptions.hotkey.platform on mac',
      defaultOptions: { hotkey: { platform: 'mac' as HotkeyPlatform } },
      activeMod: { metaKey: true },
      inactiveMod: { ctrlKey: true },
    },
    {
      name: 'defaultOptions.hotkey.platform on windows',
      defaultOptions: { hotkey: { platform: 'windows' as HotkeyPlatform } },
      activeMod: { ctrlKey: true },
      inactiveMod: { metaKey: true },
    },
    {
      name: 'defaultOptions.platform on mac',
      defaultOptions: { platform: 'mac' as HotkeyPlatform },
      activeMod: { metaKey: true },
      inactiveMod: { ctrlKey: true },
    },
  ])('matches the active HotkeysProvider $name', ({ defaultOptions, activeMod, inactiveMod }) => {
    const onCopy = vi.fn()
    render(
      <HotkeysProvider defaultOptions={defaultOptions}>
        <MenuShortcutHarness onCopy={onCopy} />
      </HotkeysProvider>,
    )

    const item = screen.getByRole('menuitem', { name: 'Copy' })

    const wrongModifier = new KeyboardEvent('keydown', {
      key: 'c',
      ...inactiveMod,
      bubbles: true,
      cancelable: true,
    })
    fireEvent(item, wrongModifier)
    expect(wrongModifier.defaultPrevented).toBe(false)
    expect(onCopy).not.toHaveBeenCalled()

    const matchingModifier = new KeyboardEvent('keydown', {
      key: 'c',
      ...activeMod,
      bubbles: true,
      cancelable: true,
    })
    fireEvent(item, matchingModifier)
    expect(matchingModifier.defaultPrevented).toBe(true)
    expect(onCopy).toHaveBeenCalledOnce()
  })

  it('ignores typing targets, portalled controls, locally claimed events, and composition', () => {
    const onCopy = vi.fn()
    render(
      <HotkeysProvider defaultOptions={{ hotkey: { platform: 'windows' } }}>
        <MenuShortcutHarness onCopy={onCopy} />
      </HotkeysProvider>,
    )

    const ignoredTargets = [
      screen.getByRole('textbox', { name: 'Menu search' }),
      screen.getByRole('combobox', { name: 'Menu select' }),
      screen.getByRole('combobox', { name: 'Menu combobox' }),
      screen.getByText('Editable child'),
      screen.getByRole('button', { name: 'Portalled control' }),
    ]

    for (const target of ignoredTargets) {
      const event = new KeyboardEvent('keydown', {
        key: 'c',
        ctrlKey: true,
        bubbles: true,
        cancelable: true,
      })
      fireEvent(target, event)
      expect(event.defaultPrevented).toBe(false)
    }

    const claimed = new KeyboardEvent('keydown', {
      key: 'c',
      ctrlKey: true,
      bubbles: true,
      cancelable: true,
    })
    fireEvent(screen.getByRole('button', { name: 'Locally claimed' }), claimed)
    expect(claimed.defaultPrevented).toBe(true)

    const composing = new KeyboardEvent('keydown', {
      key: 'c',
      ctrlKey: true,
      isComposing: true,
      bubbles: true,
      cancelable: true,
    })
    fireEvent(screen.getByRole('menuitem', { name: 'Copy' }), composing)
    expect(composing.defaultPrevented).toBe(false)
    expect(onCopy).not.toHaveBeenCalled()

    const nonEditableIsland = new KeyboardEvent('keydown', {
      key: 'c',
      ctrlKey: true,
      bubbles: true,
      cancelable: true,
    })
    fireEvent(screen.getByRole('button', { name: 'Non-editable island' }), nonEditableIsland)
    expect(nonEditableIsland.defaultPrevented).toBe(true)
    expect(onCopy).toHaveBeenCalledOnce()
  })

  it('releases undefined handlers and stops propagation while suppressing repeats for owned shortcuts', () => {
    const onCopy = vi.fn()
    const onParentKeyDown = vi.fn()
    render(
      <HotkeysProvider defaultOptions={{ hotkey: { platform: 'windows' } }}>
        <MenuShortcutHarness onCopy={onCopy} onParentKeyDown={onParentKeyDown} />
      </HotkeysProvider>,
    )

    const item = screen.getByRole('menuitem', { name: 'Copy' })

    const unclaimedDelete = new KeyboardEvent('keydown', {
      key: 'Delete',
      bubbles: true,
      cancelable: true,
    })
    fireEvent(item, unclaimedDelete)
    expect(unclaimedDelete.defaultPrevented).toBe(false)
    expect(onParentKeyDown).toHaveBeenCalledOnce()

    const initialCopy = new KeyboardEvent('keydown', {
      key: 'c',
      ctrlKey: true,
      repeat: false,
      bubbles: true,
      cancelable: true,
    })
    fireEvent(item, initialCopy)
    expect(initialCopy.defaultPrevented).toBe(true)
    expect(onCopy).toHaveBeenCalledOnce()
    expect(onParentKeyDown).toHaveBeenCalledOnce()

    const repeatedCopy = new KeyboardEvent('keydown', {
      key: 'c',
      ctrlKey: true,
      repeat: true,
      bubbles: true,
      cancelable: true,
    })
    fireEvent(item, repeatedCopy)
    expect(repeatedCopy.defaultPrevented).toBe(true)
    expect(onCopy).toHaveBeenCalledOnce()
    expect(onParentKeyDown).toHaveBeenCalledOnce()
  })

  it('enforces compile-time exhaustive canvas handlers and menu surface restriction', () => {
    const noop = () => {}

    // @ts-expect-error Missing required canvas hotkey handlers must fail type checking.
    const missingCanvasHandler: WorkflowShortcutHandlers<WorkflowCanvasHotkeyId> = {
      'workflow.save-draft': noop,
    }

    const unknownCanvasHandler: WorkflowShortcutHandlers<WorkflowCanvasHotkeyId> = {
      'workflow.save-draft': noop,
      'workflow.delete': noop,
      'workflow.copy': noop,
      'workflow.paste': noop,
      'workflow.duplicate': noop,
      'workflow.undo': noop,
      'workflow.redo': noop,
      'workflow.pointer-mode': noop,
      'workflow.hand-mode': noop,
      'workflow.comment-mode': noop,
      'workflow.organize': noop,
      'workflow.zoom-to-fit': noop,
      'workflow.zoom-to-100': noop,
      'workflow.zoom-to-50': noop,
      'workflow.zoom-out': noop,
      'workflow.zoom-in': noop,
      'workflow.download-import-log': noop,
      // @ts-expect-error Unknown shortcut IDs must fail type checking.
      'workflow.unknown-shortcut': noop,
    }

    const invalidMenuHandler: PartialWorkflowShortcutHandlers<WorkflowMenuHotkeyId> = {
      'workflow.copy': noop,
      // @ts-expect-error Canvas-only shortcuts must not be assignable to menu handlers.
      'workflow.organize': noop,
    }

    expect(missingCanvasHandler).toBeDefined()
    expect(unknownCanvasHandler).toBeDefined()
    expect(invalidMenuHandler).toBeDefined()
  })
})
