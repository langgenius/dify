import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Recipient as RecipientItem } from '../../../types'
import { cn } from '@langgenius/dify-ui/cn'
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
import { MemberOption } from './member-list'

const i18nPrefix = 'nodes.humanInput'

type Props = {
  email: string
  value: RecipientItem[]
  list: AccountWithRoleResponse[]
  labelId?: string
  onDelete: (recipient: RecipientItem) => void
  onSelect: (value: string) => void
  onAdd: (email: string) => void
  disabled?: boolean
}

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
}: Props) => {
  const { t } = useTranslation(['workflowHumanInput'])
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const [highlighted, setHighlighted] = useState<string>()

  const items = useMemo(
    () =>
      createComboboxItems(list, {
        getValue: (account) => account.id,
        getLabel: (account) => account.name,
      }),
    [list],
  )
  const searchValue = query.trim()
  const popupOpen =
    open && searchValue !== '' && list.some((account) => memberMatches(account, searchValue))

  const handleEmailAdd = (input: string) => {
    const emailAddress = input.trim()
    if (!checkEmailValid(emailAddress)) return
    const member = list.find((item) => item.email === emailAddress)
    if (value.some((item) => item.email === emailAddress || (member && item.user_id === member.id)))
      return
    if (member) onSelect(member.id)
    else onAdd(emailAddress)
    setQuery('')
  }

  return (
    <div className="p-1 pt-0">
      <Combobox<string, true, AccountWithRoleResponse>
        multiple
        modal={false}
        openOnInputClick={false}
        readOnly={disabled}
        items={items}
        filter={(account, search) => memberMatches(account, search.trim())}
        value={value.map(getRecipientKey)}
        inputValue={query}
        open={popupOpen}
        onOpenChange={setOpen}
        onInputValueChange={setQuery}
        onItemHighlighted={setHighlighted}
        onValueChange={(next, details) => {
          if (details.reason === 'escape-key') {
            details.cancel()
            return
          }
          const added = next.find((key) => !value.some((item) => getRecipientKey(item) === key))
          if (added) {
            setQuery('')
            setOpen(false)
            onSelect(added)
            return
          }
          const removed = value.find((item) => !next.includes(getRecipientKey(item)))
          if (removed) onDelete(removed)
        }}
      >
        <ComboboxInputGroup className="max-h-24 min-h-16 items-start overflow-y-auto p-2">
          <ComboboxChips aria-labelledby={value.length ? labelId : undefined}>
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
                aria-labelledby={labelId}
                placeholder={t(
                  ($) =>
                    $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.placeholder`],
                  { ns: 'workflowHumanInput' },
                )}
                className={cn(
                  'h-6 min-w-41.5 py-1',
                  value.length > 0 && 'not-focus:placeholder:text-transparent',
                )}
                onBlur={(event) => handleEmailAdd(event.currentTarget.value)}
                onKeyDown={(event) => {
                  event.stopPropagation()
                  if (isImeComposing(event)) return
                  if (event.key === 'Enter' && popupOpen && highlighted) return
                  if (event.key === 'Enter' || event.key === ' ' || event.key === ',') {
                    event.preventDefault()
                    event.preventBaseUIHandler()
                    handleEmailAdd(query)
                  }
                }}
              />
            )}
          </ComboboxChips>
        </ComboboxInputGroup>
        <ComboboxPortal>
          <ComboboxPositioner>
            <ComboboxPopup>
              <ComboboxList<AccountWithRoleResponse>>
                {(account) => {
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
                          {t(
                            ($) =>
                              $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.add`],
                            { ns: 'workflowHumanInput' },
                          )}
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
