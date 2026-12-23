import type { HumanInputV2Recipient } from '../../types'
import { useState } from 'react'
import { useKeyPress } from 'reactflow'
import Recipients from '../../components/recipients'

export function RecipientsHarness({
  initial,
  observe,
}: {
  initial: HumanInputV2Recipient[]
  observe: (value: HumanInputV2Recipient[]) => void
}) {
  // React Flow installs this document-level listener for canvas panning, including when the
  // recipient panel is outside the canvas. Happy DOM's simulated Space click misses its cancellation.
  useKeyPress('Space')
  const [value, setValue] = useState(initial)
  return (
    <Recipients
      nodeId="hitl"
      value={value}
      readonly={false}
      isTriggerMode={false}
      onChange={(next) => {
        setValue(next)
        observe(next)
      }}
    />
  )
}
