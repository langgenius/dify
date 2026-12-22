'use client'

import { useState } from 'react'
import { ReadmeDialog } from './dialog'
import { ReadmeDrawer } from './drawer'
import { useReadmePanelStore } from './store'

export default function ReadmePanel() {
  const currentPanel = useReadmePanelStore((s) => s.currentPanel)
  const closeReadmePanel = useReadmePanelStore((s) => s.closeReadmePanel)
  const [shownPanel, setShownPanel] = useState(currentPanel)

  if (currentPanel && currentPanel !== shownPanel) setShownPanel(currentPanel)

  if (!shownPanel) return null

  const open = !!currentPanel
  const onOpenChange = (nextOpen: boolean) => {
    if (!nextOpen) closeReadmePanel()
  }
  const onOpenChangeComplete = (nextOpen: boolean) => {
    if (!nextOpen) setShownPanel(undefined)
  }

  if (shownPanel.presentation === 'dialog') {
    return (
      <ReadmeDialog
        detail={shownPanel.detail}
        open={open}
        onOpenChange={onOpenChange}
        onOpenChangeComplete={onOpenChangeComplete}
        triggerId={shownPanel.triggerId}
      />
    )
  }

  return (
    <ReadmeDrawer
      detail={shownPanel.detail}
      open={open}
      onOpenChange={onOpenChange}
      onOpenChangeComplete={onOpenChangeComplete}
      triggerId={shownPanel.triggerId}
    />
  )
}
