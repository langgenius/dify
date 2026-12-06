'use client'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComboboxProps } from '@langgenius/dify-ui/combobox'
import type { Recipient } from '@/app/components/workflow/nodes/human-input/types'
import { Button } from '@langgenius/dify-ui/button'
import {
  Combobox,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxTrigger,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { useId, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { MemberInfo } from './member-list'

const i18nPrefix = 'nodes.humanInput'

const memberFilter: NonNullable<ComboboxProps<string, true, AccountWithRoleResponse>['filter']> = (
  account,
  query,
) => {
  const normalizedQuery = query.toLowerCase()
  return (
    (account.name || '').toLowerCase().includes(normalizedQuery) ||
    (account.email || '').toLowerCase().includes(normalizedQuery)
  )
}

type Props = Readonly<{
  value: Recipient[]
  email: string
  onSelect: (value: string) => void
  list: AccountWithRoleResponse[]
}>

const MemberSelector = ({ value, email, onSelect, list }: Props) => {
  const { t } = useTranslation(['common', 'workflowHumanInput'])
  const titleId = useId()
  const triggerTextId = useId()
  const rowRef = useRef<HTMLDivElement>(null)

  const memberItems = useMemo(
    () =>
      createComboboxItems(list, {
        getValue: (account) => account.id,
        getLabel: (account) => account.name,
      }),
    [list],
  )
  const selectedMemberIds = useMemo(
    () => value.flatMap((item) => (item.type === 'member' && item.user_id ? [item.user_id] : [])),
    [value],
  )
  const searchLabel = t(($) => $['operation.search'], { ns: 'common' })

  return (
    <Combobox<string, true, AccountWithRoleResponse>
      multiple
      autoHighlight
      items={memberItems}
      value={selectedMemberIds}
      onValueChange={(nextValue) => {
        nextValue.forEach((memberId) => {
          if (!selectedMemberIds.includes(memberId)) onSelect(memberId)
        })
      }}
      filter={memberFilter}
    >
      <div ref={rowRef} className="flex h-10 items-center justify-between ps-3 pe-1">
        <div className="flex grow items-center gap-2">
          <span aria-hidden="true" className="i-ri-group-line size-4 text-text-secondary" />
          <div id={titleId} className="system-sm-medium text-text-secondary">
            {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.title`], {
              ns: 'workflowHumanInput',
            })}
          </div>
        </div>
        <div className="w-21.5">
          <ComboboxTrigger
            aria-labelledby={`${titleId} ${triggerTextId}`}
            render={
              <Button
                className="w-full justify-between data-popup-open:bg-state-accent-hover"
                variant="ghost-accent"
              />
            }
          >
            <span aria-hidden="true" className="i-ri-contacts-book-line size-4" />
            <div id={triggerTextId}>
              {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.trigger`], {
                ns: 'workflowHumanInput',
              })}
            </div>
          </ComboboxTrigger>
        </div>
      </div>
      <ComboboxPortal>
        <ComboboxPositioner anchor={rowRef}>
          <ComboboxPopup aria-labelledby={titleId}>
            <ComboboxInputGroup>
              <span
                aria-hidden="true"
                className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
              />
              <ComboboxInput aria-label={searchLabel} placeholder={searchLabel} />
            </ComboboxInputGroup>
            <ComboboxEmpty>{t(($) => $.noData, { ns: 'common' })}</ComboboxEmpty>
            <ComboboxList<AccountWithRoleResponse>>
              {(account) => {
                const isSelected = selectedMemberIds.includes(account.id)

                return (
                  <ComboboxItem<string>
                    key={account.id}
                    value={account.id}
                    disabled={isSelected}
                    className="group/member"
                  >
                    <MemberInfo account={account} email={email} />
                    {isSelected ? (
                      <span className="system-xs-regular text-text-tertiary">
                        {t(
                          ($) =>
                            $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.added`],
                          { ns: 'workflowHumanInput' },
                        )}
                      </span>
                    ) : (
                      <span
                        aria-hidden="true"
                        className="hidden system-xs-medium text-text-accent group-data-highlighted/member:block"
                      >
                        {t(
                          ($) =>
                            $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.add`],
                          { ns: 'workflowHumanInput' },
                        )}
                      </span>
                    )}
                  </ComboboxItem>
                )
              }}
            </ComboboxList>
          </ComboboxPopup>
        </ComboboxPositioner>
      </ComboboxPortal>
    </Combobox>
  )
}

export default MemberSelector
