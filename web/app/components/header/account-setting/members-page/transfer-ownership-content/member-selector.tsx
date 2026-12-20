'use client'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { Field } from '@langgenius/dify-ui/field'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectIcon,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
  useSelectFilter,
} from '@langgenius/dify-ui/select'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { getAvatarInitial } from '@/utils/avatar'

type Props = Readonly<{
  value?: string
  onSelect: (value: string) => void
  exclude?: readonly string[]
}>

const formatMemberLabel = (member: Pick<AccountWithRoleResponse, 'name' | 'email'>) =>
  [member.name, member.email].filter(Boolean).join(' ')

function MemberIdentity({ member }: { member: AccountWithRoleResponse }) {
  return (
    <>
      <Avatar size="sm" aria-hidden="true">
        <AvatarFallback>{getAvatarInitial(member.name)}</AvatarFallback>
        <AvatarImage src={member.avatar_url || undefined} alt="" />
      </Avatar>
      <span className="min-w-0 grow truncate system-sm-medium text-text-secondary">
        {member.name}
      </span>
      <span dir="ltr" className="min-w-0 truncate system-xs-regular text-text-quaternary">
        {member.email}
      </span>
    </>
  )
}

export function MemberSelector({ value, onSelect, exclude }: Props) {
  const { t } = useTranslation(['common', 'workspaceMembers'])
  const label = t(($) => $['members.transferModal.transferLabel'], { ns: 'workspaceMembers' })
  const placeholder = t(($) => $['members.transferModal.transferPlaceholder'], {
    ns: 'workspaceMembers',
  })
  const searchLabel = t(($) => $['operation.search'], { ns: 'common' })
  const { contains } = useSelectFilter({ sensitivity: 'base', ignorePunctuation: false })

  const { data } = useQuery(consoleQuery.workspaces.current.members.get.queryOptions({ input: {} }))

  const membersById = useMemo(
    () => new Map((data?.accounts ?? []).map((account) => [account.id, account])),
    [data?.accounts],
  )

  const selectedMember = value ? (membersById.get(value) ?? null) : null

  const members = useMemo(
    () => (data?.accounts ?? []).filter((account) => !exclude?.includes(account.id)),
    [data?.accounts, exclude],
  )

  const memberItems = useMemo(
    () =>
      members.map((member) => ({
        value: member.id,
        label: formatMemberLabel(member),
      })),
    [members],
  )

  return (
    <Field>
      <SelectFilterProvider filter={contains}>
        <Select<string>
          items={memberItems}
          value={selectedMember?.id ?? null}
          onValueChange={(memberId) => {
            if (memberId) onSelect(memberId)
          }}
        >
          <SelectLabel>{label}</SelectLabel>
          <SelectTrigger className="gap-1.5 not-data-placeholder:py-1 not-data-placeholder:ps-2">
            <SelectValue<string> className="not-data-placeholder:flex not-data-placeholder:items-center not-data-placeholder:gap-1.5">
              {(selectedId) => {
                const member = selectedId ? membersById.get(selectedId) : null
                return member ? <MemberIdentity member={member} /> : placeholder
              }}
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectPortal>
            <SelectPositioner>
              <SelectPopup>
                <SelectInputGroup>
                  <span
                    aria-hidden="true"
                    className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                  />
                  <SelectInput
                    aria-label={searchLabel}
                    placeholder={searchLabel}
                    spellCheck={false}
                    enterKeyHint="search"
                  />
                  <SelectClear />
                </SelectInputGroup>
                <SelectEmpty>{t(($) => $.noData, { ns: 'common' })}</SelectEmpty>
                <SelectList>
                  {members.map((member) => (
                    <SelectItem<string>
                      key={member.id}
                      value={member.id}
                      label={formatMemberLabel(member)}
                    >
                      <SelectItemText className="flex items-center gap-2">
                        <MemberIdentity member={member} />
                      </SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                </SelectList>
              </SelectPopup>
            </SelectPositioner>
          </SelectPortal>
        </Select>
      </SelectFilterProvider>
    </Field>
  )
}
