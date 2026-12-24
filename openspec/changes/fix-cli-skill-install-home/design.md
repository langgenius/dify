# Design

Resolve home shorthand only at the skill installation destination. Use the operating system's home directory and accept its native separator alongside `/`. Match only the leading shorthand to preserve explicit relative paths and names such as `~shared`.

Exercise the command through the CLI fixture with separate temporary home and working directories. Pass the path as a literal argv entry so the test does not depend on the shell.
