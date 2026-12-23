import type { Credential } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { Badge } from '@langgenius/dify-ui/badge'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { memo, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import CredentialItem from './authorized/credential-item'

/** An existing credential, or the choice to add a new one. */
export type CredentialSelection = Credential | 'new'

type CredentialSelectorProps = {
  selection?: CredentialSelection
  credentials: Credential[]
  onSelect: (selection: CredentialSelection) => void
  disabled?: boolean
  notAllowAddNewCredential?: boolean
}
const CredentialSelector = ({
  selection,
  credentials,
  onSelect,
  disabled,
  notAllowAddNewCredential,
}: CredentialSelectorProps) => {
  const { t } = useTranslation(['common', 'modelProvider'])
  const [open, setOpen] = useState(false)
  const handleSelect = useCallback(
    (selection: CredentialSelection) => {
      setOpen(false)
      onSelect(selection)
    },
    [onSelect],
  )
  const selectedCredential = selection === 'new' ? undefined : selection
  const newCredentialLabel = t(($) => $['modelProvider.auth.addNewModelCredential'], {
    ns: 'modelProvider',
  })
  const selectedLabel = selection === 'new' ? newCredentialLabel : selection?.credential_name

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        disabled={disabled}
        render={
          <button
            type="button"
            className="flex h-8 w-full items-center justify-between rounded-lg bg-components-input-bg-normal px-2 text-start system-sm-regular"
          />
        }
      >
        {selection && (
          <span className="flex items-center">
            {selectedCredential && <StatusDot className="ms-1 me-2 shrink-0" />}
            <span
              className="truncate system-sm-regular text-components-input-text-filled"
              title={selectedLabel}
            >
              {selectedLabel}
            </span>
            {selectedCredential?.from_enterprise && <Badge>Enterprise</Badge>}
          </span>
        )}
        {!selection && (
          <span className="grow truncate system-sm-regular text-components-input-text-placeholder">
            {t(($) => $['modelProvider.auth.selectModelCredential'], { ns: 'modelProvider' })}
          </span>
        )}
        <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4 text-text-quaternary" />
      </PopoverTrigger>
      <PopoverContent
        sideOffset={0}
        className="w-(--anchor-width) rounded-xl border-[0.5px] border-current bg-components-panel-bg-blur p-0"
      >
        <PopoverTitle className="sr-only">
          {t(($) => $['modelProvider.auth.selectModelCredential'], { ns: 'modelProvider' })}
        </PopoverTitle>
        <div className="max-h-80 overflow-y-auto p-1">
          {credentials.map((credential) => (
            <CredentialItem
              key={credential.credential_id}
              credential={credential}
              disableDelete
              disableEdit
              disableRename
              onItemClick={handleSelect}
              showSelectedIcon
              selectedCredentialId={selectedCredential?.credential_id}
            />
          ))}
        </div>
        {!notAllowAddNewCredential && (
          <button
            type="button"
            className="flex h-10 w-full items-center border-t border-t-divider-subtle px-7 text-start system-xs-medium text-text-accent-light-mode-only focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-state-accent-solid"
            onClick={() => handleSelect('new')}
          >
            <span aria-hidden="true" className="me-1 i-ri-add-line size-4" />
            {newCredentialLabel}
          </button>
        )}
      </PopoverContent>
    </Popover>
  )
}

export default memo(CredentialSelector)
