import type { DatasourceCredentialResponse } from '@dify/contracts/api/console/auth/types.gen'
import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { CredentialIcon } from '@/app/components/datasets/common/credential-icon'

type TriggerProps = {
  currentCredential: DatasourceCredentialResponse | undefined
  isOpen: boolean
}

const Trigger = ({ currentCredential, isOpen }: TriggerProps) => {
  const { avatar_url, name = '' } = currentCredential || {}

  return (
    <div
      className={cn(
        'flex cursor-pointer items-center gap-x-2 rounded-md p-1 pe-2',
        isOpen ? 'bg-state-base-hover' : 'hover:bg-state-base-hover',
      )}
    >
      <CredentialIcon avatarUrl={avatar_url ?? undefined} name={name} size={20} />
      <div className="flex grow items-center gap-x-1 overflow-hidden">
        <span className="grow truncate system-md-semibold text-text-secondary">{name}</span>
        <span
          aria-hidden="true"
          className="i-ri-arrow-down-s-line size-4 shrink-0 text-text-secondary"
        />
      </div>
    </div>
  )
}

export default React.memo(Trigger)
