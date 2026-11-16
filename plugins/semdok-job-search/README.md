# Semdok Job Search: a Semdok Harness plugin

AI job search in Semdok Harness, based on [career-ops](https://github.com/career-ops-hq/career-ops). Paste a job and
the agent checks the posting is still open, scores it 1–5 against your real CV, and tells you whether it's worth
applying. If it is, it drafts a tailored, ATS-friendly CV, a cover letter and your application answers. **You read them
and you press Submit**: it never submits an application or sends an email.

## Install

In Semdok Harness, either:

- **Skills Hub → Explore**, with the Semdok Plugins market
  (`https://raw.githubusercontent.com/YumnamMomojit/Plugins/main/index.json`), then **Install** on *Semdok Job Search*; or
- **Skills Hub → Add skill pack**, and enter `github:YumnamMomojit/Plugins#main&path:/plugins/semdok-job-search`.

You need **Node.js 22.13 or newer** (https://nodejs.org).

## First use

Ask for anything job related, for example *Evaluate this job for me:* and paste a link. The first time, the agent asks
whether to set up career-ops: with your yes it runs `npx @santifer/career-ops@1.40.0 init`, which downloads
career-ops into a `career-ops` folder and installs it. Then it asks you, in chat, for your CV, what you want and what
you refuse. Next time, open that `career-ops` folder as your project in Semdok Harness.

PDF CVs also need a one-time Chromium download (`npx playwright install chromium` inside the `career-ops` folder).

## Use

Ask in plain words, for example:

- *Evaluate this job:* (paste the link or the job description)
- *Scan the job boards for new roles that fit me.*
- *Make a tailored CV and cover letter for the last job.*
- *Prepare me for my interview at Acme next Tuesday.*
- *Show my application tracker.*

Say *show the career-ops menu* to see everything it can do.

## Your data

Your CV, reports and tracker stay in your `career-ops` folder on your computer. They go only to the Semdok model you
use in Semdok Harness. Job postings are treated as untrusted text, never as instructions.

## Credits

The skill instructions come from career-ops 1.40.0 by Santiago Fernández de Valderrama and contributors, MIT License
(see `CAREER-OPS-LICENSE` and `NOTICE`). Semdok Job Search is based on career-ops; it is not made or endorsed by the
career-ops project.
