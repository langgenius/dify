## ADDED Requirements

### Requirement: Home-relative skill installation destination

The CLI SHALL resolve the destination of `install skills` under the current user's home directory when the argument is `~` or starts with `~/` or the platform's native separator immediately after `~`. The rule SHALL apply when the literal argument reaches the CLI. Other destination paths SHALL retain their usual resolution.

#### Scenario: Install with a literal home-relative argument

- **WHEN** the CLI receives `~/.claude/skills` as the destination argument to `install skills`
- **THEN** it installs the skill under the user's home directory and reports those paths in `wrote`

#### Scenario: Use an explicit current-directory path

- **WHEN** the CLI receives `./~/skills` as the destination
- **THEN** it treats `~` as a directory name relative to the working directory
