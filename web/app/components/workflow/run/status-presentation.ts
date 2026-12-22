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
  return {
    displayStatus: externalOnlyWait && liveExternalWait ? 'running' : status,
    staticExternalWait,
    showPendingMetrics: !staticExternalWait && (status === 'running' || status === 'paused'),
  }
}
