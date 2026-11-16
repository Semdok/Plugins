// Semdok Job Search: adds the career-ops skill (https://github.com/career-ops-hq/career-ops, MIT) so the Semdok
// Harness agent can evaluate jobs against your CV, tailor CVs and cover letters, and track applications. The skill
// installs career-ops itself on first use, only after the user agrees. Nothing here runs a command or a network call.
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

export const name = 'semdok-job-search'
export const inject = ['skills']

const SKILL = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'skill', 'career-ops.md'), 'utf8')

export function apply(ctx) {
  ctx.skills.register({
    name: 'career-ops',
    description: 'Job search with career-ops: check a job is still open, score it 1-5 against your CV, tailor an ATS-friendly CV and cover letter, draft application answers, prepare for interviews and track applications. Use when the user pastes a job link or job description, or asks about finding jobs, CVs, cover letters, interviews or applications. Drafts only; the user always submits.',
    whenToUse: 'When the user pastes a job URL or job description, or asks to find jobs, evaluate a role, tailor a CV or cover letter, prepare for an interview, follow up, or track applications.',
    source: 'runtime',
    content: SKILL,
  })
}
