'use client'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Recipient } from '@/app/components/workflow/nodes/human-input/types'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  useSelectFilter,
} from '@langgenius/dify-ui/select'
import { useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { MemberOption } from './member-option'

const i18nPrefix = 'nodes.humanInput'

type MemberId = AccountWithRoleResponse['id']

type Props = {
  value: Recipient[]
  email: string
  onSelect: (value: MemberId) => void
  list: AccountWithRoleResponse[]
  labelId?: string
}

const formatMemberLabel = (account: Pick<AccountWithRoleResponse, 'name' | 'email'>) =>
  [account.name, account.email].filter(Boolean).join(' ')

const MemberSelector = ({ value, email, onSelect, list, labelId }: Props) => {
  const { t } = useTranslation(['common', 'workflowHumanInput'])
  const triggerLabelId = useId()
  const { contains } = useSelectFilter({ sensitivity: 'base', ignorePunctuation: false })

  const titleLabel = t(
    ($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.title`],
    { ns: 'workflowHumanInput' },
  )
  const triggerLabel = t(
    ($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.trigger`],
    { ns: 'workflowHumanInput' },
  )
  const searchLabel = t(($) => $['operation.search'], { ns: 'common' })

  const selectedMemberIds = useMemo(
    () => value.flatMap((item) => (item.user_id ? [item.user_id] : [])),
    [value],
  )
  const selectedMemberIdSet = useMemo(() => new Set(selectedMemberIds), [selectedMemberIds])

  const memberItems = useMemo(
    () =>
      list.map((account) => ({
        value: account.id,
        label: formatMemberLabel(account),
      })),
    [list],
  )

  return (
    <SelectFilterProvider filter={contains}>
      <Select<MemberId, true>
        multiple
        items={memberItems}
        value={selectedMemberIds}
        onValueChange={(nextIds) => {
          const addedId = nextIds.find((id) => !selectedMemberIdSet.has(id))
          if (addedId) onSelect(addedId)
        }}
      >
        <SelectTrigger
          aria-labelledby={labelId ? `${labelId} ${triggerLabelId}` : triggerLabelId}
          className="gap-1 bg-transparent px-3.5 py-0 whitespace-nowrap text-components-button-secondary-accent-text select-none hover:bg-state-accent-hover focus-visible:bg-state-accent-hover data-placeholder:text-components-button-secondary-accent-text data-popup-open:bg-state-accent-hover"
        >
          <span aria-hidden="true" className="i-ri-contacts-book-line size-4 shrink-0" />
          <span id={triggerLabelId} className="system-sm-medium">
            {triggerLabel}
          </span>
        </SelectTrigger>
        <SelectPortal>
          <SelectPositioner align="end">
            <SelectPopup
              aria-labelledby={labelId}
              aria-label={labelId ? undefined : titleLabel}
              className="min-w-[min(max(var(--anchor-width),20rem),var(--available-width))]"
            >
              <SelectInputGroup>
                <span
                  aria-hidden="true"
                  className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                />
                <SelectInput
                  aria-label={searchLabel}
                  placeholder={searchLabel}
                  enterKeyHint="search"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                />
                <SelectClear />
              </SelectInputGroup>
              <SelectEmpty>{t(($) => $.noData, { ns: 'common' })}</SelectEmpty>
              <SelectList
                aria-labelledby={labelId}
                aria-label={labelId ? undefined : titleLabel}
                className="max-h-62"
              >
                {list.map((account) => {
                  const isSelected = selectedMemberIdSet.has(account.id)
                  return (
                    <SelectItem<MemberId>
                      key={account.id}
                      value={account.id}
                      label={formatMemberLabel(account)}
                      disabled={isSelected}
                      className="h-auto min-h-8 gap-2 py-1.5"
                    >
                      <SelectItemText className="flex items-center gap-2">
                        <MemberOption account={account} email={email} />
                      </SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  )
                })}
              </SelectList>
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </SelectFilterProvider>
  )
}

export default MemberSelector
