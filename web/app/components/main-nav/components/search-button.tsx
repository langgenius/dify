'use client'

import { Badge } from '@langgenius/dify-ui/badge'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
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
      <Badge render={<kbd />} size="md" aria-hidden="true">
        {formatForDisplay(GOTO_ANYTHING_HOTKEY, { parts: true }).map((key) => (
          <span key={key}>{key}</span>
        ))}
      </Badge>
    </DialogTrigger>
  )
}
