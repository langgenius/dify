import { getAdjacentFocusTargets } from '@/utils/get-adjacent-focus-targets'

/** The entries of the cards around `card`, in the order focus should fall back when it is removed. */
export function getAdjacentResourceCardEntries(card: HTMLLIElement | null) {
  return getAdjacentFocusTargets(card, (sibling) =>
    sibling.querySelector<HTMLElement>(':scope > [data-resource-card-entry]'),
  )
}
