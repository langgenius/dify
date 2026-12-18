'use client'

import * as React from 'react'

type OverlayModality = {
  modal: boolean
  nestedInNonModal: boolean
}

const topLevelModality: OverlayModality = { modal: true, nestedInNonModal: false }

const OverlayModalityContext = React.createContext<OverlayModality | null>(null)

type OverlayModalityProviderProps = {
  modal: boolean | 'trap-focus' | undefined
  children: React.ReactNode
}

function OverlayModalityProvider({ modal, children }: OverlayModalityProviderProps) {
  const parent = React.use(OverlayModalityContext)
  const isModal = modal !== false && modal !== 'trap-focus'
  const nestedInNonModal = parent !== null && !parent.modal
  const value = React.useMemo(
    () => ({ modal: isModal, nestedInNonModal }),
    [isModal, nestedInNonModal],
  )

  return <OverlayModalityContext value={value}>{children}</OverlayModalityContext>
}

function useOverlayModality() {
  return React.use(OverlayModalityContext) ?? topLevelModality
}

export { OverlayModalityProvider, useOverlayModality }
