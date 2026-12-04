import type { DatasourceCredentialResponse } from '@dify/contracts/api/console/auth/types.gen'
import { RiCheckLine } from '@remixicon/react'
import * as React from 'react'
import { useCallback } from 'react'
import { CredentialIcon } from '@/app/components/datasets/common/credential-icon'

type ItemProps = {
  credential: DatasourceCredentialResponse
  isSelected: boolean
  onCredentialChange: (credentialId: string) => void
}

const Item = ({ credential, isSelected, onCredentialChange }: ItemProps) => {
  const { avatar_url, name } = credential

  const handleCredentialChange = useCallback(() => {
    onCredentialChange(credential.id)
  }, [credential.id, onCredentialChange])

  return (
    <button
      type="button"
      className="flex w-full items-center gap-x-2 rounded-lg p-2 text-start hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      onClick={handleCredentialChange}
    >
      <CredentialIcon avatarUrl={avatar_url ?? undefined} name={name} size={20} />
      <span className="grow truncate system-sm-medium text-text-secondary">{name}</span>
      {isSelected && <RiCheckLine className="size-4 shrink-0 text-text-accent" />}
    </button>
  )
}

export default React.memo(Item)
