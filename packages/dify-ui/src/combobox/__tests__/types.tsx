import type {
  ComboboxActions,
  ComboboxChangeEventDetails,
  ComboboxChangeEventReason,
  ComboboxHighlightEventDetails,
  ComboboxInputGroupProps,
  ComboboxProps,
} from '@langgenius/dify-ui/combobox'
import {
  Combobox,
  ComboboxClear,
  ComboboxCollection,
  ComboboxGroup,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxInputTrigger,
  ComboboxItem,
  ComboboxList,
  ComboboxValue,
  createComboboxItems,
  useComboboxFilteredItems,
} from '@langgenius/dify-ui/combobox'
import * as React from 'react'
import { expectTypeOf } from 'vite-plus/test'

type UserId = `user-${string}`

type User = {
  id: UserId
  name: string
}

type UserGroup = {
  label: string
  items: readonly User[]
}

const users: readonly User[] = [
  { id: 'user-1', name: 'Alice' },
  { id: 'user-2', name: 'Bob' },
]

const userGroups: readonly UserGroup[] = [{ label: 'Workspace', items: users }]

export function comboboxActionsTypeContract() {
  const actionsRef = React.createRef<ComboboxActions>()
  expectTypeOf(actionsRef.current).toEqualTypeOf<
    NonNullable<ComboboxProps<string>['actionsRef']>['current']
  >()
  return <Combobox actionsRef={actionsRef} />
}

export function comboboxVariantTypeContracts(optionalSize?: 'sm' | 'md' | 'lg') {
  expectTypeOf<ComboboxInputGroupProps['size']>().toEqualTypeOf<'sm' | 'md' | 'lg' | undefined>()

  const validSizes = (
    <React.Fragment>
      <ComboboxInputGroup size={undefined} />
      <ComboboxInputGroup size={optionalSize}>
        <ComboboxInput />
        <ComboboxClear />
        <ComboboxInputTrigger />
      </ComboboxInputGroup>
    </React.Fragment>
  )
  // @ts-expect-error ComboboxInputGroup size does not accept null.
  const inputGroup = <ComboboxInputGroup size={null} />
  // @ts-expect-error ComboboxInputGroup only supports sm, md, and lg sizes.
  const unsupportedGroupSize = <ComboboxInputGroup size="xl" />
  // @ts-expect-error ComboboxInput inherits size from ComboboxInputGroup.
  const input = <ComboboxInput size="lg" />

  return { validSizes, inputGroup, unsupportedGroupSize, input }
}

export function comboboxSingleAndMultipleContracts(
  selectedUser: User | null,
  selectedUsers: readonly User[],
) {
  const single = (
    <Combobox<User>
      items={users}
      value={selectedUser}
      onValueChange={(value, details) => {
        expectTypeOf(value).toEqualTypeOf<User | null>()
        expectTypeOf(details).toEqualTypeOf<ComboboxChangeEventDetails>()
        expectTypeOf(details.reason).toEqualTypeOf<ComboboxChangeEventReason>()
        details.cancel()
      }}
      onItemHighlighted={(highlighted, details) => {
        expectTypeOf(highlighted).toEqualTypeOf<User | undefined>()
        expectTypeOf(details).toEqualTypeOf<ComboboxHighlightEventDetails>()
      }}
    >
      <ComboboxValue<User>>
        {(selected) => {
          expectTypeOf(selected).toEqualTypeOf<User | null>()
          return selected?.name ?? 'Select user'
        }}
      </ComboboxValue>
      <ComboboxList<User>>
        {(item, index) => {
          expectTypeOf(item).toEqualTypeOf<User>()
          expectTypeOf(index).toEqualTypeOf<number>()
          return <ComboboxItem<User> value={item}>{item.name}</ComboboxItem>
        }}
      </ComboboxList>
    </Combobox>
  )

  const multiple = (
    <Combobox<User, true>
      multiple
      items={users}
      value={selectedUsers}
      onValueChange={(value, details) => {
        expectTypeOf(value).toEqualTypeOf<User[]>()
        expectTypeOf(details).toEqualTypeOf<ComboboxChangeEventDetails>()
      }}
    >
      <ComboboxValue<User, true>>
        {(selected) => {
          expectTypeOf(selected).toEqualTypeOf<readonly User[] | null>()
          return selected?.map((user) => user.name).join(', ') ?? 'Anyone'
        }}
      </ComboboxValue>
    </Combobox>
  )

  const inferredMultiple = (
    <Combobox
      multiple
      items={users}
      defaultValue={users}
      onValueChange={(value) => {
        expectTypeOf(value).toEqualTypeOf<User[]>()
      }}
    />
  )

  // @ts-expect-error Multiple=true requires passing the multiple prop.
  const missingMultipleProp = <Combobox<User, true> items={users} value={selectedUsers} />
  // @ts-expect-error Multiple=true cannot be paired with multiple={false}.
  const falseMultipleProp = <Combobox<User, true> multiple={false} items={users} />
  // @ts-expect-error Single selection rejects an array value.
  const arrayValueInSingle = <Combobox<User> items={users} value={selectedUsers} />
  // @ts-expect-error Multiple selection rejects a scalar object value.
  const scalarValueInMultiple = <Combobox<User, true> multiple items={users} value={users[0]} />
  const nonNullableSingleCallback = (
    <Combobox<User>
      items={users}
      // @ts-expect-error Single-selection onValueChange must handle null when cleared.
      onValueChange={(_value: User) => {}}
    />
  )
  // @ts-expect-error ComboboxItem value must match its explicit Value type.
  const wrongItemValue = <ComboboxItem<User> value="user-1">Alice</ComboboxItem>

  return {
    single,
    multiple,
    inferredMultiple,
    missingMultipleProp,
    falseMultipleProp,
    arrayValueInSingle,
    scalarValueInMultiple,
    nonNullableSingleCallback,
    wrongItemValue,
  }
}

function ComboboxFilteredGroupsList() {
  const filteredGroups = useComboboxFilteredItems<UserGroup>()
  expectTypeOf(filteredGroups).toEqualTypeOf<UserGroup[]>()

  return (
    <ComboboxList<UserGroup>>
      {(group) => (
        <ComboboxGroup<User> key={group.label} items={group.items}>
          <ComboboxCollection<User>>
            {(item, index) => {
              expectTypeOf(item).toEqualTypeOf<User>()
              expectTypeOf(index).toEqualTypeOf<number>()
              return <ComboboxItem<UserId> value={item.id}>{item.name}</ComboboxItem>
            }}
          </ComboboxCollection>
        </ComboboxGroup>
      )}
    </ComboboxList>
  )
}

export function comboboxCreateItemsContracts(
  selectedId: UserId | null,
  selectedIds: readonly UserId[],
) {
  const flatItems = createComboboxItems(users, {
    getValue: (user) => {
      expectTypeOf(user).toEqualTypeOf<User>()
      return user.id
    },
    getLabel: (user) => user.name,
  })

  const singleFromCollection = (
    <Combobox
      items={flatItems}
      value={selectedId}
      onValueChange={(value) => {
        expectTypeOf(value).toEqualTypeOf<UserId | null>()
      }}
      onItemHighlighted={(highlighted) => {
        expectTypeOf(highlighted).toEqualTypeOf<UserId | undefined>()
      }}
    >
      <ComboboxList<User>>
        {(user) => <ComboboxItem<UserId> value={user.id}>{user.name}</ComboboxItem>}
      </ComboboxList>
    </Combobox>
  )

  const multipleFromCollection = (
    <Combobox<UserId, true, User>
      multiple
      items={flatItems}
      value={selectedIds}
      onValueChange={(value) => {
        expectTypeOf(value).toEqualTypeOf<UserId[]>()
      }}
    />
  )

  const groupedItems = createComboboxItems<User, UserId>(userGroups, {
    getValue: (user) => user.id,
    getLabel: (user) => user.name,
  })

  const groupedComposition = (
    <Combobox<UserId, false, User>
      items={groupedItems}
      onValueChange={(value) => {
        expectTypeOf(value).toEqualTypeOf<UserId | null>()
      }}
    >
      <ComboboxFilteredGroupsList />
    </Combobox>
  )

  // @ts-expect-error Collection infers Value=UserId from getValue, not source User objects.
  const mismatchedCollectionValue = <Combobox items={flatItems} value={users[0]} />

  type LeafWithItemsField = { id: UserId; name: string; items: string[] }
  const invalidGroupShapedLeaf = createComboboxItems<LeafWithItemsField, UserId>(
    // @ts-expect-error Source items cannot define an `items` array property because Base UI treats it as a group.
    [{ id: 'user-1', name: 'Alice', items: ['nested'] }],
    {
      getValue: (item) => item.id,
      getLabel: (item) => item.name,
    },
  )

  return {
    singleFromCollection,
    multipleFromCollection,
    groupedComposition,
    mismatchedCollectionValue,
    invalidGroupShapedLeaf,
  }
}
