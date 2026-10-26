# Future features

## Clean the Bot scratch folder

- Each Bot has one scratch folder (`<worktree_root>/bots/<bot>/scratch`) shared by all its
  jobs; agents keep caches and test work there, and nothing removes it.
- Proposal: per-job scratch under the job worktree, or a size and age limit applied by the
  worker after each job. Found 2026-10-26 (P-20261026-036 on Cleo).
