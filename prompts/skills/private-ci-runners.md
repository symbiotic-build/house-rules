## Private-repository CI runners

- GitHub-hosted Actions runners (`ubuntu-*`, `macos-*`, `windows-*`, any other GitHub-hosted runner, or conditional fallbacks to GitHub-hosted runners) are **forbidden** on private repositories.
- Private repositories must run CI exclusively on Spaceport CI (`spaceport/ci`) or operator-owned `$0` self-hosted runners.
- Never add, re-enable, or trigger GitHub-hosted `.github/workflows/*.yml` jobs on a private repository, and classify any PR doing so as **Blocking**.
