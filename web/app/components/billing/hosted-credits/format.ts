const whole = new Intl.NumberFormat('en-US')
const scale = 1_000_000n

/** All amounts stay in integer microcredits until the final render. */
export function exactCredits(raw: string | bigint, showPlus = false) {
  const amount = BigInt(raw)
  const magnitude = amount < 0n ? -amount : amount
  const sign = amount < 0n ? '-' : showPlus && amount > 0n ? '+' : ''
  return `${sign}${whole.format(magnitude / scale)}.${String(magnitude % scale).padStart(6, '0')}`
}

/** Nonnegative overview amounts round half up. Only the tooltip shows a signed deficit. */
export function overviewCredits(raw: string | bigint) {
  const amount = BigInt(raw)
  if (amount <= 0n) return '0'
  if (amount < 10_000n) return '<0.01'
  const cents = (amount + 5_000n) / 10_000n
  const decimal = String(cents % 100n)
    .padStart(2, '0')
    .replace(/0+$/, '')
  return decimal ? `${whole.format(cents / 100n)}.${decimal}` : whole.format(cents / 100n)
}

export function creditUsage(signedBalance: string, effectiveQuota: string) {
  const remaining = BigInt(signedBalance)
  const total = BigInt(effectiveQuota)
  const used = total > remaining ? total - remaining : 0n
  const exhausted = remaining < 0n || (total > 0n && remaining === 0n)
  const low = remaining > 0n && remaining * 10n <= total
  // Compute thresholds with integers. Only the CSS/ARIA percentage needs a numeric ratio.
  const percent = exhausted ? 100 : total > 0n ? (Number(used) / Number(total)) * 100 : 0
  return { used, percent, low, exhausted }
}
