'use client'

import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import { getAvatarInitial } from '@/utils/avatar'

type Props = {
  name?: string | null
  email?: string | null
  avatarUrl?: string | null
  workspace?: string
  onSwitch?: () => void
}

export function SignedInAccount({ name, email, avatarUrl, workspace, onSwitch }: Props) {
  const { t } = useTranslation(['oauth'])
  return (
    <div className="flex flex-col gap-2 rounded-xl bg-background-section-burn-inverted p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <Avatar size="lg" aria-hidden="true">
            <AvatarFallback>{getAvatarInitial(name || email)}</AvatarFallback>
            <AvatarImage src={avatarUrl || undefined} alt="" />
          </Avatar>
          <div>
            {name && <div className="system-md-medium text-text-secondary">{name}</div>}
            {email && <div className="system-xs-regular text-text-tertiary">{email}</div>}
          </div>
        </div>
        {onSwitch && (
          <Button variant="tertiary" size="small" onClick={onSwitch}>
            {t(($) => $.switchAccount)}
          </Button>
        )}
      </div>
      {workspace && (
        <div className="flex items-center gap-2 system-sm-medium text-text-secondary">
          <span aria-hidden="true" className="i-ri-building-line size-4 shrink-0" />
          {workspace}
        </div>
      )}
    </div>
  )
}
