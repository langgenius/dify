'use client'

import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Kbd } from '@langgenius/dify-ui/kbd'
import {
  formatHotkey,
  parseHotkey,
  useDefaultHotkeysOptions,
  useFormatForDisplay,
} from '@tanstack/react-hotkeys'
import { useTranslation } from 'react-i18next'
import { gotoAnythingDialogHandle } from '@/app/components/goto-anything/handles'
import { GOTO_ANYTHING_HOTKEY } from '@/app/components/goto-anything/hotkeys'

export function MainNavSearchButton() {
  const formatForDisplay = useFormatForDisplay()
  const { platform } = useDefaultHotkeysOptions()
  const { t } = useTranslation(['app'])
  const ariaKeyShortcuts = platform
    ? formatHotkey(parseHotkey(GOTO_ANYTHING_HOTKEY, platform))
    : undefined

  return (
    <DialogTrigger
      handle={gotoAnythingDialogHandle}
      render={
        <button
          type="button"
          aria-label={t(($) => $['gotoAnything.searchTitle'], { ns: 'app' })}
          aria-keyshortcuts={ariaKeyShortcuts}
          className="flex h-8 items-center gap-1.5 overflow-hidden rounded-[10px] p-2 text-text-tertiary transition-colors hover:bg-state-base-hover hover:text-text-secondary"
        />
      }
    >
      <span aria-hidden className="i-custom-vender-main-nav-quick-search h-4 w-4" />
      <Kbd
        aria-hidden="true"
        className="h-4.5 min-w-0 shrink-0 rounded-[5px] border border-divider-deep bg-components-badge-bg-dimm px-1 py-0.5 system-2xs-medium-uppercase text-text-tertiary"
      >
        {formatForDisplay(GOTO_ANYTHING_HOTKEY, { parts: true }).map((key) => (
          <span key={key}>{key}</span>
        ))}
      </Kbd>
    </DialogTrigger>
  )
}
