// Responses API (OpenAI / OpenRouter) and Gemini generateContent API
export function parseDocsAuditResponse(payload) {
  if (!payload || typeof payload !== 'object' || payload.error || (payload.status && payload.status !== 'completed')) {
    throw new Error('Documentation audit response was not completed successfully')
  }
  let text = ''
  if (Array.isArray(payload.candidates)) {
    if (payload.promptFeedback?.blockReason) {
      throw new Error('Documentation audit response was blocked by safety filters')
    }
    const candidate = payload.candidates[0]
    if (!candidate || (candidate.finishReason && candidate.finishReason !== 'STOP')) {
      throw new Error('Documentation audit response was not completed successfully')
    }
    const geminiParts = (candidate.content?.parts || [])
      .filter(part => typeof part.text === 'string')
      .map(part => part.text)
    text = geminiParts.join('\n')
  } else {
    const messages = (payload.output || []).filter(item => item.type === 'message' && item.role === 'assistant')
    const parts = messages.flatMap(item => (item.content || [])
      .filter(content => content.type === 'output_text' && typeof content.text === 'string')
      .map(content => content.text))
    text = parts.length ? parts.join('\n') : (typeof payload.output_text === 'string' ? payload.output_text : '')
  }
  const fenced = text.trim().match(/^```(?:json)?\s*([\s\S]*?)\s*```$/)
  let report
  try { report = JSON.parse(fenced ? fenced[1] : text) }
  catch { throw new Error('Documentation audit did not return a valid JSON report') }
  if (!report || typeof report.passed !== 'boolean' || !Array.isArray(report.findings)
    || report.findings.some(finding => typeof finding !== 'string')) {
    throw new Error('Documentation audit report has an invalid schema')
  }
  return report
}
