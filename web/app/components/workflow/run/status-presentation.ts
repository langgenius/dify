export const getDisplayStatus = (status: string, externalWait = false, humanInputWait = false) =>
  status === 'paused' && externalWait && !humanInputWait ? 'running' : status
