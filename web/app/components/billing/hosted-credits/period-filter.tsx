import type { CreditPeriod } from './dates'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Input } from '@langgenius/dify-ui/input'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { validateRange } from './dates'

type PeriodProps = { period: CreditPeriod; today: string; onChange: (period: CreditPeriod) => void }

function CustomRange({ period, today, onChange }: PeriodProps) {
  const { t } = useTranslation(['billing', 'common'])
  const [start, setStart] = useState(period.kind === 'custom' ? period.start : '')
  const [end, setEnd] = useState(period.kind === 'custom' ? period.end : '')
  const [submitted, setSubmitted] = useState(false)
  const error = validateRange(start, end, today)
  return (
    <form
      className="contents"
      noValidate
      onSubmit={(event) => {
        event.preventDefault()
        setSubmitted(true)
        if (!error) onChange({ kind: 'custom', start, end })
      }}
    >
      <DialogHeader>
        <DialogTitle>{t(($) => $['hostedCredits.custom'], { ns: 'billing' })}</DialogTitle>
      </DialogHeader>
      <DialogBody className="flex flex-col gap-3">
        <label className="flex flex-col gap-1 system-sm-medium">
          {t(($) => $['hostedCredits.start'], { ns: 'billing' })}
          <Input type="date" value={start} onValueChange={setStart} max={today} required />
        </label>
        <label className="flex flex-col gap-1 system-sm-medium">
          {t(($) => $['hostedCredits.end'], { ns: 'billing' })}
          <Input type="date" value={end} onValueChange={setEnd} max={today} required />
        </label>
        {submitted && error && (
          <p role="alert" className="system-sm-regular text-text-destructive">
            {t(($) => $[error], { ns: 'billing' })}
          </p>
        )}
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button variant="secondary" />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <Button type="submit" variant="primary">
          {t(($) => $['hostedCredits.apply'], { ns: 'billing' })}
        </Button>
      </DialogFooter>
    </form>
  )
}

const choices = ['allTime', 'today', 'last7Days', 'last30Days', 'custom'] as const

export function PeriodFilter({ period, today, onChange }: PeriodProps) {
  const { t } = useTranslation(['billing'])
  const [open, setOpen] = useState(false)
  return (
    <>
      <Menu>
        <MenuTrigger
          render={
            <Button variant="secondary" className="min-w-36 justify-between bg-background-body" />
          }
        >
          {period.kind === 'custom'
            ? `${period.start} – ${period.end}`
            : t(($) => $[`hostedCredits.${period.kind}`])}
          <span aria-hidden className="i-ri-arrow-down-s-line size-4 text-text-tertiary" />
        </MenuTrigger>
        <MenuContent align="start" className="min-w-40">
          {choices.map((kind) => (
            <MenuItem
              key={kind}
              onClick={() => (kind === 'custom' ? setOpen(true) : onChange({ kind }))}
            >
              {t(($) => $[`hostedCredits.${kind}`])}
              {period.kind === kind && (
                <span aria-hidden className="ms-auto i-ri-check-line size-4 text-text-accent" />
              )}
            </MenuItem>
          ))}
        </MenuContent>
      </Menu>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="w-96">
          <CustomRange
            period={period}
            today={today}
            onChange={(range) => {
              onChange(range)
              setOpen(false)
            }}
          />
        </DialogContent>
      </Dialog>
    </>
  )
}
