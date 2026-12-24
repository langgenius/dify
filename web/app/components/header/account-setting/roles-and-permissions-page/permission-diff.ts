export type PermissionChange = { key: string; added: boolean }

export function getPermissionChanges(
  saved: readonly string[],
  draft: ReadonlySet<string>,
): PermissionChange[] {
  const savedKeys = new Set(saved)
  return [
    ...[...draft].filter((key) => !savedKeys.has(key)).map((key) => ({ key, added: true })),
    ...saved.filter((key) => !draft.has(key)).map((key) => ({ key, added: false })),
  ]
}
