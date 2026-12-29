import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Recipient as RecipientItem } from '../../../types'
import {
  Combobox,
  ComboboxChips,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { isImeComposing } from '@/utils/ime'
import EmailItem from './email-item'
import { memberMatches } from './filter-members'
import { MemberOption } from './member-option'

const i18nPrefix = 'nodes.humanInput'

type Props = {
  email: string
  value: RecipientItem[]
  list: AccountWithRoleResponse[]
  labelId?: string
  onDelete: (recipients: RecipientItem[]) => void
  onSelect: (value: string) => void
  onAdd: (email: string) => void
  disabled?: boolean
  inputLabel?: string
}

type Option =
  | { type: 'member'; account: AccountWithRoleResponse }
  | { type: 'email'; email: string }

const getRecipientKey = (recipient: RecipientItem) =>
  (recipient.type === 'member' ? recipient.user_id : recipient.email) ?? ''

const checkEmailValid = (email: string) => /^[^\s@]+@[^\s@][^\s.@]*\.[^\s@]+$/.test(email)

const EmailInput = ({
  email,
  value,
  list,
  labelId,
  onDelete,
  onSelect,
  onAdd,
  disabled = false,
  inputLabel,
}: Props) => {
  const { t } = useTranslation(['workflowHumanInput', 'workflow'])
  const [query, setQuery] = useState('')

  const typedEmail = query.trim()
  const isAdded = (emailAddress: string) => {
    const member = list.find((item) => item.email === emailAddress)
    return value.some(
      (item) => item.email === emailAddress || (!!member && item.user_id === member.id),
    )
  }
  const offersTypedEmail =
    checkEmailValid(typedEmail) &&
    !list.some((item) => item.email === typedEmail) &&
    !isAdded(typedEmail)

  const items = useMemo(
    () =>
      createComboboxItems<Option, string>(
        [
          ...list.map((account) => ({ type: 'member' as const, account })),
          ...(offersTypedEmail ? [{ type: 'email' as const, email: typedEmail }] : []),
        ],
        {
          getValue: (option) => (option.type === 'member' ? option.account.id : option.email),
          getLabel: (option) => (option.type === 'member' ? option.account.name : option.email),
        },
      ),
    [list, offersTypedEmail, typedEmail],
  )

  const addTypedEmail = () => {
    if (!checkEmailValid(typedEmail) || isAdded(typedEmail)) return
    const member = list.find((item) => item.email === typedEmail)
    if (member) onSelect(member.id)
    else onAdd(typedEmail)
    setQuery('')
  }

  const addLabel = t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.add`], {
    ns: 'workflowHumanInput',
  })

  return (
    <div className="p-1 pt-0">
      <Combobox<string, true, Option>
        multiple
        autoHighlight
        openOnInputClick={false}
        readOnly={disabled}
        items={items}
        filter={(option, search) =>
          option.type === 'email' || memberMatches(option.account, search.trim())
        }
        value={value.map(getRecipientKey)}
        inputValue={query}
        onInputValueChange={setQuery}
        onOpenChange={(open, details) => {
          if (!open && (details.reason === 'focus-out' || details.reason === 'outside-press'))
            addTypedEmail()
        }}
        onValueChange={(next) => {
          const added = next.find((key) => !value.some((item) => getRecipientKey(item) === key))
          if (added) {
            if (list.some((account) => account.id === added)) onSelect(added)
            else onAdd(added)
            return
          }
          const removed = value.filter((item) => !next.includes(getRecipientKey(item)))
          if (removed.length) onDelete(removed)
        }}
      >
        <ComboboxInputGroup className="max-h-24 items-start overflow-y-auto">
          <ComboboxChips
            aria-labelledby={value.length ? labelId : undefined}
            className="min-h-16 content-start"
          >
            {value.map((item) => {
              const member = list.find((account) => account.id === item.user_id)
              return (
                <EmailItem
                  key={getRecipientKey(item)}
                  email={email}
                  data={member ?? item}
                  disabled={disabled}
                  isError={item.type === 'member' && !member}
                />
              )
            })}
            {!disabled && (
              <ComboboxInput
                aria-label={inputLabel}
                aria-labelledby={labelId}
                placeholder={t(
                  ($) =>
                    $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.placeholder`],
                  { ns: 'workflowHumanInput' },
                )}
                aria-description={
                  value.length
                    ? t(($) => $['nodes.humanInputV2.recipients.selectionHint'], {
                        ns: 'workflow',
                        count: value.length,
                      })
                    : undefined
                }
                onKeyDown={(event) => {
                  event.stopPropagation()
                  if (isImeComposing(event)) return
                  if (event.key === ',' || event.key === ' ') {
                    event.preventDefault()
                    addTypedEmail()
                  }
                }}
              />
            )}
          </ComboboxChips>
        </ComboboxInputGroup>
        <ComboboxPortal>
          <ComboboxPositioner className="data-empty:hidden">
            <ComboboxPopup>
              <ComboboxList<Option>>
                {(option) => {
                  if (option.type === 'email') {
                    return (
                      <ComboboxItem
                        key={`email:${option.email}`}
                        value={option.email}
                        className="group flex py-1 ps-2 pe-3"
                      >
                        <span
                          aria-hidden="true"
                          className="flex size-6 shrink-0 items-center justify-center text-text-tertiary"
                        >
                          <span className="i-ri-mail-line size-4" />
                        </span>
                        <div className="grow truncate system-sm-medium text-text-secondary">
                          {option.email}
                        </div>
                        <div className="hidden system-xs-medium text-text-accent group-data-highlighted:block">
                          {addLabel}
                        </div>
                      </ComboboxItem>
                    )
                  }
                  const { account } = option
                  const isSelected = value.some((item) => item.user_id === account.id)
                  return (
                    <ComboboxItem
                      key={account.id}
                      value={account.id}
                      disabled={isSelected}
                      className="group flex py-1 ps-2 pe-3"
                    >
                      <MemberOption account={account} email={email} />
                      {isSelected ? (
                        <div className="system-xs-regular text-text-tertiary">
                          {t(
                            ($) =>
                              $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.added`],
                            { ns: 'workflowHumanInput' },
                          )}
                        </div>
                      ) : (
                        <div className="hidden system-xs-medium text-text-accent group-hover:block group-data-highlighted:block">
                          {addLabel}
                        </div>
                      )}
                    </ComboboxItem>
                  )
                }}
              </ComboboxList>
            </ComboboxPopup>
          </ComboboxPositioner>
        </ComboboxPortal>
      </Combobox>
    </div>
  )
}

export default EmailInput
