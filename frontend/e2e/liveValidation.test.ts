import { expect, test } from 'vitest'
import type { Source } from '../src/api'
import { verificationContract } from '../src/lifecycle'
import { requireCompleteAnswer } from './liveValidation'

const answer = {
  status: 'completed',
  validation: {
    quality: 'complete', verification_contract: verificationContract, verification_wire: 'verification-v4-target-id',
    checked_claims: 1, supported_claims: 1,
    original_request_answered: true, unanswered_questions: [],
  },
  report: 'RDB stores snapshots. [W-1]',
  sources: [{ id: 'W-1', kind: 'web', access: 'fulltext', text: 'RDB stores snapshots.' } as Source],
}

test('a complete answer needs a cited full-text web source', () => {
  expect(() => requireCompleteAnswer(answer)).not.toThrow()
  expect(() => requireCompleteAnswer({ ...answer, status: 'failed' })).toThrow(/status=failed/)
  expect(() => requireCompleteAnswer({ ...answer, report: 'RDB stores snapshots.\n- [W-1] Source' })).toThrow(/citation/)
  expect(() => requireCompleteAnswer({ ...answer, sources: [{ ...answer.sources[0], access: 'summary' }] })).toThrow(/citation/)
})

test.each([
  { quality: 'partial' }, { verification_pending: true }, { verification_contract: 'legacy' },
  { verification_wire: 'legacy' }, { verification_wire: undefined },
  { checked_claims: 0, supported_claims: 0 }, { supported_claims: 0 },
  { original_request_answered: false }, { unanswered_questions: ['What about AOF?'] },
])('a completed run with %j cannot pass live acceptance', fields => {
  expect(() => requireCompleteAnswer({ ...answer, validation: { ...answer.validation, ...fields } })).toThrow()
})
