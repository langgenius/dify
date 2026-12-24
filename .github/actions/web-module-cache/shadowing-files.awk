# Usage: awk -f shadowing-files.awk <cached file list> <current file list>
# Vitest reuses a cached import while its target exists. Print new files that may win resolution
# over an old target, such as `foo.ts` over `foo.tsx` or `foo/index.ts`.
function stem(path) {
  sub(/\.(mjs|js|mts|ts|jsx|tsx|json)$/, "", path)
  return path
}
FILENAME == ARGV[1] {
  known[$0]
  stems[stem($0)]
  while (sub(/\/[^\/]*$/, "")) stems[$0]
  next
}
!($0 in known) && (stem($0) in stems || /(^|\/)package\.json$/)
