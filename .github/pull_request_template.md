<!--
The title and this description become the commit message on main.
Write them for someone reading the history later, and name no AI tool.
-->

## What this changes

<!-- The behaviour before and after, and why. One behaviour per pull request. -->

Part of #

## Type of change

<!-- Tick exactly one, and add the matching changelog label. -->

- [ ] Breaking change (`changelog:breaking-change`)
- [ ] New feature (`changelog:feature`)
- [ ] Improvement to an existing feature (`changelog:enhancement`)
- [ ] Bug fix (`changelog:fix`)
- [ ] Security fix (`changelog:security`)
- [ ] Documentation only (`changelog:docs`)
- [ ] Nothing a user would notice: CI, tests, tooling, refactoring (`changelog:skip`)

## Breaking change for self-hosters

<!--
Leave out unless this is a breaking change. Written for the person running an
instance, and copied into the release notes: what stops working, and exactly
what they do before or after upgrading (a variable to set, a setting to
change, a step to run). If nothing is required of them, it is not breaking.
-->

## This pull request

- [ ] Adds or changes a migration (additive, or the description says why not)
- [ ] Adds, renames or removes an environment variable (`.env.example` updated)
- [ ] Changes the API (`openapi.json` regenerated with `make schema`)
- [ ] Changes something a person sees, and was checked in a browser

## How it was verified

<!--
What was built, what a test now constrains, and what was seen running.
Say what was not verified.
-->
