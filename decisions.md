# Decisions

## CI credentials

CI credentials live only in the secret store, and workflows refer to them by name. Each rotation has a
named owner and is its own change. Agents may report credential problems but may never read, copy or
replace credentials.
