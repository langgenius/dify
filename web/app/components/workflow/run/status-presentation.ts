export function getRunStatusPresentation({
  status,
  externalWait,
  humanInputWait,
  liveExternalWait,
}: {
  status: string
  externalWait?: boolean
  humanInputWait?: boolean
  liveExternalWait: boolean
}) {
  const externalOnlyWait = status === 'paused' && externalWait && !humanInputWait
  const staticExternalWait = Boolean(externalOnlyWait && !liveExternalWait)
  const displayStatus = externalOnlyWait && liveExternalWait ? 'running' : status
  return {
    displayStatus,
    staticExternalWait,
    showPendingMetrics: displayStatus === 'running',
  }
}
