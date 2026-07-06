# Upstream tracking

This repository is Southeast Exhibits' fork of the open-source
[3dsmax-mcp](https://github.com/cl0nazepamm/3dsmax-mcp) MCP server.

- **Upstream:** https://github.com/cl0nazepamm/3dsmax-mcp
- **Forked at:** commit `5dc07923534a16fdbb139d9f1a07795078c38049`
  ("Release 1.0.6 with native keyframes") on 2026-07-06
- **License:** MIT (unchanged from upstream — see [LICENSE](../LICENSE))

## Pulling upstream changes

One-time setup:

    git remote add upstream https://github.com/cl0nazepamm/3dsmax-mcp.git

To sync:

    git fetch upstream
    git checkout master
    git merge upstream/master   # resolve conflicts, prefer upstream for shared files

**Policy: merge, don't rebase.** Never rebase published history in this fork;
merge upstream into our branches so our commit SHAs stay stable.
