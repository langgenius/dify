'use client'

import * as React from 'react'

type OverlayModality = {
  modal: boolean
  /** Whether a nested modal overlay renders its own backdrop, which Base UI omits by default. */
  needsBackdrop: boolean
}

const topLevelModality: OverlayModality = { modal: true, needsBackdrop: false }

const OverlayModalityContext = React.createContext<OverlayModality | null>(null)

type OverlayModalityProviderProps = {
  modal: boolean | 'trap-focus' | undefined
  children: React.ReactNode
}

function OverlayModalityProvider({ modal, children }: OverlayModalityProviderProps) {
  const parent = React.use(OverlayModalityContext)
  const isModal = modal !== false && modal !== 'trap-focus'
  const needsBackdrop = isModal && parent !== null
  const value = React.useMemo(() => ({ modal: isModal, needsBackdrop }), [isModal, needsBackdrop])

  return <OverlayModalityContext value={value}>{children}</OverlayModalityContext>
}

/** Wraps modal content so overlays rendered inside it share the backdrop that is already below. */
function SharedBackdropProvider({ children }: { children: React.ReactNode }) {
  const modality = React.use(OverlayModalityContext)

  return (
    <OverlayModalityContext value={modality?.modal ? null : modality}>
      {children}
    </OverlayModalityContext>
  )
}

function useOverlayModality() {
  return React.use(OverlayModalityContext) ?? topLevelModality
}

export { OverlayModalityProvider, SharedBackdropProvider, useOverlayModality }
