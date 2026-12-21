import type { Run } from '../src/api'
import { verificationContract } from '../src/lifecycle'

export function requireCompleteAnswer(run: Pick<Run, 'status' | 'validation' | 'report' | 'sources'>) {
  const v = run.validation
  if (run.status !== 'completed' || v.quality !== 'complete') {
    throw new Error(`Expected a complete answer, received status=${run.status}, quality=${v.quality}, reasons=${JSON.stringify(v.reasons || [])}`)
  }
  if (v.verification_contract !== verificationContract || v.verification_wire !== 'verification-v4-target-id') {
    throw new Error('The verification contract or wire version is not current')
  }
  if (v.verification_pending || !Number.isInteger(v.checked_claims) ||
      v.checked_claims < 1 || v.supported_claims !== v.checked_claims) {
    throw new Error('The answer lacks fully verified claims')
  }
  if (v.original_request_answered !== true || !Array.isArray(v.unanswered_questions) || v.unanswered_questions.length) {
    throw new Error('The original request or a research question remains unanswered')
  }
  // The bibliography repeats each citation even if no claim cites it in the body.
  const body = run.report.split('\n').filter(line => !line.startsWith('- ['))
  if (!run.sources.some(source => source.kind === 'web' && source.access === 'fulltext' &&
      source.text.trim() && body.some(line => line.includes(`[${source.id}]`)))) {
    throw new Error('The report lacks a full-text web citation')
  }
}
